"""Several applications running at once on one shared link, with a policy choosing who is
served next.

`qnetbench.contention` models this as a queue of demands and assumes what each is worth.
Here the applications really run, so what comes back is measured. The same mixes can go
through both, which shows where the queue predicts execution and where it does not.

The modelling decisions are kept changeable on purpose. Four are fields of `ExecutionModel`,
whose defaults are:

    1. arrivals         "paced": a tenant's k-th request goes out no earlier than a schedule,
                        which gives a like-for-like comparison with the queue model.
                        Alternative: "closed_loop", all start together with no schedule.
    2. aging            "held_qubits": a new pair is fresh, and qubits decay while held.
                        Alternatives: "queue_wait" as in the queue model, or "none".
       memory_noise     "dephasing" on held qubits. Alternative: "depolarizing".
    3. missed_deadline  "serve_late": served anyway, with a violation in the trace.
                        Alternative: "drop", where the request uses no link capacity and the
                        application gets a maximally mixed pair, since none can handle
                        being refused one.
    4. service_unit     "pair": the policy chooses again after every pair.
                        Alternative: "request", where a request keeps the link until done.

The other two are structural, and changing them means changing code:

    5. One trace per tenant, each valid under the unchanged trace schema, plus a small
       manifest (`TenantsRun.write`). A single merged trace needs a tenant field on each
       event, which is a contract change.
    6. Two-role applications on one link (`_check_scope`), or, with `placement`, on two
       leaves of a star whose hub swaps their pairs (`qnetbench.backends.reference.switch`).
       When `topology` is passed (`qnetbench.backends.reference.network`), tenants of any
       role count may share the network by mapping each tenant's roles onto physical nodes
       (`{role: node}` in `placement`; 2-role tenants may also pass `(u, v)`).

Tenants do not compete for memory qubits or node time, only for the link.
"""

from __future__ import annotations

import json
import math
import typing
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

import numpy as np

from qnetbench.api.application import Application
from qnetbench.api.types import Demand
from qnetbench.apps import get_app
from qnetbench.backends.reference import ReferenceBackend
from qnetbench.backends.reference.backend import _age_fidelity
from qnetbench.backends.reference.engine import Engine
from qnetbench.backends.reference.link import (
    LinkRequest,
    LinkServer,
    MissedDeadline,
    ServiceUnit,
    StoredPair,
)
from qnetbench.backends.reference.network import NetworkServer, TenantPlacement
from qnetbench.backends.reference.qstate import MemoryNoise
from qnetbench.backends.reference.switch import SwitchServer
from qnetbench.characterize.provenance import write_atomic
from qnetbench.contention import ContentionResult, Tenant, arrival_times
from qnetbench.harness.runner import _checked_override, _parse_arbitration
from qnetbench.metrics.report import compute_report
from qnetbench.policies.base import Policy
from qnetbench.topology import Edge, LinkModel, Topology, default_topology, line2
from qnetbench.trace.events import ContractViolation, EntanglementRequested, Event
from qnetbench.trace.io import write_trace

Arrivals = Literal["paced", "closed_loop"]
Aging = Literal["held_qubits", "queue_wait", "none"]
Service = Literal["on_demand", "ticks", "free_running"]
SupplyName = Literal["reference", "sequence", "netsquid", "tracefile"]

# SeQUeNCe's rate emerges from its protocol rather than being set. Measured at 1 ms classical
# delay, it makes 85, 153, 393 and 653 pairs/s with 1, 2, 5 and 10 memories, and distance barely
# matters. So a requested rate maps to a memory count, which gets close but not exactly there.
_SEQUENCE_PAIRS_PER_MEMORY = 75.0


@dataclass(frozen=True)
class ExecutionModel:
    """How concurrent execution behaves. See the module docstring for why each default."""

    arrivals: Arrivals = "paced"
    aging: Aging = "held_qubits"
    memory_noise: MemoryNoise = "dephasing"
    missed_deadline: MissedDeadline = "serve_late"
    service_unit: ServiceUnit = "pair"
    # Not one of the six decisions. "on_demand" makes a pair when one is wanted, taking the
    # supply's own time. "ticks" is the queue model's clock of one pair per period, kept so the
    # two can be compared. "free_running" generates regardless on the supply's own timeline and
    # holds the newest `storage` pairs, so a pair can age before it is delivered.
    service: Service = "on_demand"
    storage: int = 1
    stored_pair: StoredPair = "newest"

    def __post_init__(self) -> None:
        hints = typing.get_type_hints(type(self))
        for name, value in asdict(self).items():
            allowed = typing.get_args(hints[name])
            if allowed and value not in allowed:
                raise ValueError(f"{name} must be one of {allowed}, got {value!r}")
        if self.storage < 1:
            raise ValueError(f"storage must be at least 1, got {self.storage}")
        if self.service == "free_running" and self.service_unit != "pair":
            raise ValueError('a free-running link hands over one pair at a time: use "pair"')


# Everything set the way `qnetbench.contention` assumes, for measuring the distance to it.
AS_QUEUE_MODEL = ExecutionModel(aging="queue_wait", missed_deadline="drop", service="ticks")


@dataclass(frozen=True)
class TenantSpec:
    """One application instance on the shared link."""

    name: str
    app: str
    cfg: Mapping[str, object] = field(default_factory=dict)
    arrivals: tuple[float, ...] = ()  # earliest time of each k-th request; empty means none
    demand_override: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class TenantsRun:
    """One trace per tenant, and what produced them."""

    traces: dict[str, list[Event]]
    tenants: tuple[TenantSpec, ...]
    arbitration: str
    seed: int
    model: ExecutionModel
    link: LinkModel
    supply: str
    coherence_time: float
    placement: Mapping[str, tuple[str, str] | dict[str, str]] | None = None
    topology: str | None = None

    def manifest(self) -> dict[str, object]:
        extra: dict[str, object] = {}
        if self.topology is not None:
            extra["topology"] = self.topology
        if self.placement is not None:
            extra["placement"] = {
                name: list(ends) if isinstance(ends, tuple) else dict(ends)
                for name, ends in self.placement.items()
            }
        return {
            **extra,
            "arbitration": self.arbitration,
            "seed": self.seed,
            "supply": self.supply,
            "model": asdict(self.model),
            "link": asdict(self.link),
            "coherence_time": None if math.isinf(self.coherence_time) else self.coherence_time,
            "tenants": [
                {"name": t.name, "app": t.app, "trace": f"{t.name}.jsonl"} for t in self.tenants
            ],
        }

    def write(self, out_dir: Path) -> None:
        out_dir.mkdir(parents=True, exist_ok=True)
        for name, events in self.traces.items():
            write_trace(out_dir / f"{name}.jsonl", events)
        write_atomic(out_dir / "manifest.json", json.dumps(self.manifest(), indent=2) + "\n")


def _check_scope(
    tenants: Sequence[TenantSpec], *, allow_multipartite: bool = False
) -> dict[str, Application]:
    names = [t.name for t in tenants]
    if not names:
        raise ValueError("need at least one tenant")
    if len(set(names)) != len(names):
        raise ValueError(f"tenant names must be unique, got {names}")
    apps: dict[str, Application] = {}
    for tenant in tenants:
        app = get_app(tenant.app)
        if not allow_multipartite and len(app.roles()) != 2:
            raise NotImplementedError(
                f"{tenant.app!r} has {len(app.roles())} roles. Single-link and star-switch "
                "runs cover two-role applications (decision 6 in qnetbench.tenancy); pass "
                "`topology=...` with a role-to-node `placement` dict for multipartite tenants."
            )
        apps[tenant.name] = app
    return apps


def _tenant_seed(seed: int, index: int, count: int) -> int:
    if count == 1:
        return seed  # so that one tenant reproduces `run_once` exactly
    return int(np.random.SeedSequence([seed, index]).generate_state(1)[0])


def _supply_backend(
    supply: str,
    link: LinkModel,
    classical_latency: float | None,
    seed: int,
    window_s: float,
    **options: Any,
) -> ReferenceBackend:
    """One link description, mapped onto each supply. `link.attempt_latency` is the mean time
    per pair on all three, which sets a rate on each rather than a classical delay."""
    if supply == "reference":
        return ReferenceBackend(line2(link=link), seed=seed)
    rate = 1.0 / link.attempt_latency
    delay = link.attempt_latency if classical_latency is None else classical_latency
    topology = line2(link=LinkModel(delay, link.link_fidelity, 0.0, link.noise))
    if supply == "sequence":
        from qnetbench.backends.sequence import SequenceBackend

        options.setdefault("memo_size", max(1, round(rate / _SEQUENCE_PAIRS_PER_MEMORY)))
        return SequenceBackend(topology, seed=seed, window_s=window_s, **options)
    if supply == "netsquid":
        from qnetbench.backends.netsquid import NetSquidBackend

        options.setdefault("frequency", rate)
        return NetSquidBackend(topology, seed=seed, window_s=window_s, **options)
    if supply == "tracefile":
        from qnetbench.backends.tracefile import TraceFileBackend

        if "trace_path" not in options:
            raise ValueError(
                "supply='tracefile' requires supply_options={'trace_path': <path>}"
            )
        return TraceFileBackend(topology, seed=seed, **options)
    raise ValueError(f"supply must be one of {typing.get_args(SupplyName)}, got {supply!r}")


def _reset(policy: object) -> None:
    reset = getattr(policy, "reset", None)
    if reset is not None:
        reset()


def _switch(
    engine: Engine,
    tenants: Sequence[TenantSpec],
    placement: Mapping[str, tuple[str, str]],
    *,
    policy: Policy | None,
    model: ExecutionModel,
    link: LinkModel,
    classical_latency: float | None,
    coherence_time: float,
    supply: str,
    seed: int,
    supply_window: float,
    supply_options: Mapping[str, Any] | None,
) -> SwitchServer:
    """A switch at the hub of a star, with a leg of its own supply to every leaf in use."""
    missing = [t.name for t in tenants if t.name not in placement]
    if missing:
        raise ValueError(f"tenants with no placement on the star: {missing}")
    if model.service != "on_demand" or model.service_unit != "pair":
        raise NotImplementedError(
            'a star supports service="on_demand" with service_unit="pair" only, got '
            f"{model.service!r} and {model.service_unit!r}"
        )
    leaves = sorted({leaf for name in placement for leaf in placement[name]})
    legs = {}
    for index, leaf in enumerate(leaves):
        leg_seed = int(np.random.SeedSequence([seed, 7919, index]).generate_state(1)[0])
        supplier = _supply_backend(
            supply, link, classical_latency, leg_seed, supply_window, **(supply_options or {})
        )
        legs[leaf] = lambda _src, _dst, pairs, s=supplier: s._sample_pairs("alice", "bob", pairs)
    return SwitchServer(
        engine,
        legs,
        placement,
        policy=policy,
        missed_deadline=model.missed_deadline,
        announce_delay=link.attempt_latency if classical_latency is None else classical_latency,
        hub_coherence=coherence_time if model.aging == "held_qubits" else math.inf,
        noise=link.noise,
    )


def _network(
    engine: Engine,
    tenants: Sequence[TenantSpec],
    apps: Mapping[str, Application],
    topology: Topology,
    placement: Mapping[str, TenantPlacement],
    *,
    policy: Policy | None,
    model: ExecutionModel,
    link: LinkModel,
    classical_latency: float | None,
    coherence_time: float,
    supply: str,
    seed: int,
    supply_window: float,
    supply_options: Mapping[str, Any] | None,
) -> NetworkServer:
    """A general multi-hop swapping server over `topology`, with per-edge supplies."""
    missing = [t.name for t in tenants if t.name not in placement]
    if missing:
        raise ValueError(f"tenants with no placement on {topology.name!r}: {missing}")
    for t in tenants:
        roles = apps[t.name].roles()
        entry = placement[t.name]
        if isinstance(entry, tuple):
            if len(roles) != 2:
                raise ValueError(
                    f"tenant {t.name!r} ({t.app!r}) has {len(roles)} roles ({roles}); "
                    "pass a {role: node} mapping in `placement` instead of a 2-tuple"
                )
        elif set(entry.keys()) != set(roles):
            raise ValueError(
                f"tenant {t.name!r} ({t.app!r}) placement keys {sorted(entry)} "
                f"must match its roles {sorted(roles)}"
            )
    if model.service != "on_demand" or model.service_unit != "pair":
        raise NotImplementedError(
            'a multi-hop topology supports service="on_demand" with service_unit="pair" only, '
            f"got {model.service!r} and {model.service_unit!r}"
        )
    edge_supplies: dict[Edge, Any] = {}
    for index, (u, v) in enumerate(topology.edges()):
        edge_key = frozenset((u, v))
        edge_link = topology.link(u, v)
        edge_seed = int(np.random.SeedSequence([seed, 104729, index]).generate_state(1)[0])
        supplier = _supply_backend(
            supply,
            edge_link,
            classical_latency,
            edge_seed,
            supply_window,
            **(supply_options or {}),
        )
        edge_supplies[edge_key] = (
            lambda _src, _dst, pairs, s=supplier: s._sample_pairs("alice", "bob", pairs)
        )
    return NetworkServer(
        engine,
        topology,
        edge_supplies,
        placement,
        policy=policy,
        missed_deadline=model.missed_deadline,
        announce_delay=link.attempt_latency if classical_latency is None else classical_latency,
        hub_coherence=coherence_time if model.aging == "held_qubits" else math.inf,
    )


def run_tenants(
    tenants: Sequence[TenantSpec],
    *,
    seed: int = 0,
    arbitration: str = "native",
    link: LinkModel | None = None,
    classical_latency: float | None = None,
    coherence_time: float = math.inf,
    model: ExecutionModel | None = None,
    supply: str = "reference",
    supply_window: float = 1.0,
    supply_options: Mapping[str, Any] | None = None,
    placement: Mapping[str, TenantPlacement] | None = None,
    topology: Topology | None = None,
) -> TenantsRun:
    """Run `tenants` together, sharing one link, and return a trace for each.

    `link` describes entanglement generation. Its `attempt_latency` is also the classical
    delay unless `classical_latency` says otherwise, as in `run_once`.

    `coherence_time` is what the model's `aging` applies. For "queue_wait" it is the time
    constant of a pair's fidelity, and for "held_qubits" it is each qubit's own, so a pair
    held on both sides decays twice as fast.

    Fixing `seed` fixes the supply, so policies are compared on the same sequence of pairs.
    `supply_window` is how many seconds of pairs a simulator supply generates up front, and a
    run that needs more stops with an error saying so. `supply_options` go to that backend, such
    as `{"timing": "exponential"}` on NetSquid or `{"memo_size": 50}` on SeQUeNCe.

    `placement` without `topology` runs two-role tenants on a star instead of one link: it
    names the two leaves each tenant's roles sit on, and every leaf has its own link to a hub,
    described by `link`, whose switch swaps a pair from each leg into the tenant's end-to-end
    pair. Only on-demand service is supported there, and with "held_qubits" aging the pair that
    reaches the hub first decays while it waits for the other.

    `topology` with `placement` runs tenants on an arbitrary multi-hop `Topology` via
    `NetworkServer`. Two-role tenants may be placed as `(u, v)` or `{role: node}`; tenants with
    more than two roles must be placed as `{role: node}` covering every role of the application.
    Each entanglement request routes between the physical nodes assigned to its `(src, dst)`
    roles.
    """
    if math.isnan(coherence_time) or coherence_time <= 0.0:
        raise ValueError(f"coherence_time must be > 0 (or inf), got {coherence_time!r}")
    if classical_latency is not None and (
        not math.isfinite(classical_latency) or classical_latency < 0.0
    ):
        raise ValueError(
            f"classical_latency must be finite and >= 0, got {classical_latency!r}"
        )
    model = model or ExecutionModel()
    link = link or LinkModel()
    apps = _check_scope(tenants, allow_multipartite=topology is not None)
    label, policy = _parse_arbitration(arbitration)
    _reset(policy)

    engine = Engine()
    server: LinkServer | SwitchServer | NetworkServer
    if topology is not None:
        if placement is None:
            raise ValueError("`placement` is required when `topology` is given")
        server = _network(
            engine,
            tenants,
            apps,
            topology,
            placement,
            policy=typing.cast("Policy | None", policy),
            model=model,
            link=link,
            classical_latency=classical_latency,
            coherence_time=coherence_time,
            supply=supply,
            seed=seed,
            supply_window=supply_window,
            supply_options=supply_options,
        )
    elif placement is None:
        supplier = _supply_backend(
            supply, link, classical_latency, seed, supply_window, **(supply_options or {})
        )
        server = LinkServer(
            engine,
            lambda _src, _dst, pairs: supplier._sample_pairs("alice", "bob", pairs),
            policy=typing.cast("Policy | None", policy),
            service_unit=model.service_unit,
            missed_deadline=model.missed_deadline,
            period=link.attempt_latency if model.service == "ticks" else None,
            storage=model.storage if model.service == "free_running" else None,
            stored_pair=model.stored_pair,
        )
    else:
        star_placement: dict[str, tuple[str, str]] = {}
        for tname, entry in placement.items():
            if not isinstance(entry, tuple):
                raise ValueError(
                    f"star-switch placement for {tname!r} expects a (leaf_a, leaf_b) 2-tuple; "
                    "pass `topology=...` for role-dict placements"
                )
            star_placement[tname] = entry
        server = _switch(
            engine,
            tenants,
            star_placement,
            policy=typing.cast("Policy | None", policy),
            model=model,
            link=link,
            classical_latency=classical_latency,
            coherence_time=coherence_time,
            supply=supply,
            seed=seed,
            supply_window=supply_window,
            supply_options=supply_options,
        )
    tenant_link = (
        link if classical_latency is None else replace(link, attempt_latency=classical_latency)
    )

    backends: dict[str, ReferenceBackend] = {}
    for index, tenant in enumerate(tenants):
        app = apps[tenant.name]
        roles = app.roles()
        backend = ReferenceBackend(
            default_topology(roles, link=tenant_link),
            seed=_tenant_seed(seed, index, len(tenants)),
            arbitration=label,
            coherence_time=coherence_time if model.aging == "queue_wait" else math.inf,
            engine=engine,
        )
        backend.shared_link = server
        backend.tenant = tenant.name
        backend.queue_wait_aging = model.aging == "queue_wait"
        backend.demand_override = _checked_override(dict(tenant.demand_override))
        if model.arrivals == "paced":
            backend.arrivals = tenant.arrivals
        if model.aging == "held_qubits" and not math.isinf(coherence_time):
            backend.enable_memory(coherence_time, model.memory_noise)
        backend.start(app, dict(tenant.cfg), {role: role for role in roles})
        backends[tenant.name] = backend

    server.start()
    engine.run()

    saved_placement: dict[str, tuple[str, str] | dict[str, str]] | None = None
    if placement is not None:
        saved_placement = {
            name: entry if isinstance(entry, tuple) else dict(entry)
            for name, entry in placement.items()
        }

    return TenantsRun(
        traces={name: backend.collect() for name, backend in backends.items()},
        tenants=tuple(tenants),
        arbitration=label,
        seed=seed,
        model=model,
        link=link,
        supply=supply,
        coherence_time=coherence_time,
        placement=saved_placement,
        topology=None if topology is None else topology.name,
    )


def contract_satisfaction(
    events: Sequence[Event], *, ignore: Sequence[str] = ("staleness",)
) -> float:
    """The fraction of a trace's requests with no contract violation, as `simulate` scores
    them. Staleness is ignored by default because the queue model does not check it."""
    requested = {e.req_id for e in events if isinstance(e, EntanglementRequested)}
    if not requested:
        return 1.0
    failed = {
        e.req_id
        for e in events
        if isinstance(e, ContractViolation) and e.violation not in ignore
    }
    return 1.0 - len(failed & requested) / len(requested)


def application_utility(events: Sequence[Event]) -> float:
    """What the application itself reported, as the metrics report defines it."""
    return compute_report(events).app_utility


def queue_model_on_link(
    tenants: Sequence[Tenant],
    policy: Policy,
    *,
    capacity: float,
    link_fidelity: float,
    coherence_time: float,
) -> ContentionResult:
    """`contention.simulate`, computed by the link server with no applications running.

    It has to give the same answer, which is what makes the server trustworthy as the
    thing the applications then run on. Any gap between the queue model and execution is
    therefore down to the applications and the physics, not the server.
    """
    _reset(policy)
    engine = Engine()
    server = LinkServer(
        engine,
        lambda _src, _dst, _pairs: (0.0, [link_fidelity]),
        policy=policy,
        service_unit="pair",
        missed_deadline="drop",
        period=1.0 / capacity,
    )
    arrivals = sorted(
        (
            (when, index, tenant)
            for index, tenant in enumerate(tenants)
            for when in arrival_times(tenant)
        ),
        key=lambda item: item[0],
    )
    met: list[tuple[str, bool]] = []

    def enter(when: float, index: int, tenant: Tenant) -> None:
        deadline = when + tenant.budget if tenant.budget is not None else None
        limit = deadline if deadline is not None else math.inf

        def served(
            _latency: float, fidelities: list[float], waited: float, _last: bool, _stored: float
        ) -> None:
            delivered = _age_fidelity(fidelities[0], waited, coherence_time)
            met.append((tenant.app, delivered >= tenant.min_fidelity and engine.now <= limit))

        def dropped(_pairs: int) -> None:
            met.append((tenant.app, False))

        request = LinkRequest(
            src="t",
            dst="l",
            remaining=1,
            demand=Demand(min_fidelity=tenant.min_fidelity, deadline=deadline),
            arrival=when,
            on_served=served,
            on_dropped=dropped,
            tenant=f"{tenant.app}-{index}",
        )
        engine.call_at(when, lambda: server.submit(request))

    for when, index, tenant in arrivals:
        enter(when, index, tenant)
    engine.run()

    result = ContentionResult(policy=policy.name)
    if met:
        result.aggregate_utility = sum(ok for _, ok in met) / len(met)
    result.violation_rate = 1.0 - result.aggregate_utility
    for app in {app for app, _ in met}:
        outcomes = [ok for name, ok in met if name == app]
        result.per_app[app] = sum(outcomes) / len(outcomes)
    return result
