"""Canonical multi-tenant scheduling scenarios and policy scoring.

Packages the five reference scheduling scenarios so any `Policy` (built-in or loaded
from ``module.path:Object``) can be evaluated against the built-in baselines from
Python or via ``qnetbench score``:

    deadline_heavy   four distributed_gate tenants and one qkd tenant, paced (32 seeds)
    fidelity_heavy   two bqc, two chsh and one qkd tenant, paced (32 seeds)
    verifiers        two position_verification tenants beside three qkd tenants (64 seeds)
    gates            two distributed_gate (|+/->) tenants beside three qkd tenants, T2=50ms
    switch           two verifiers, two qkd tenants and |+/-> gates on a four-leaf star

All five run on the default execution model at 160 pairs/s with link fidelity 0.99
and 1 ms classical delay, matching ``scripts/paper/reference_scores.py``.
"""

from __future__ import annotations

import importlib
import json
import math
import statistics
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass

from qnetbench.contention import (
    COHERENCE_TIME,
    DRAWS,
    N_REQUESTS,
    Tenant,
    arrival_times,
    default_mixes,
)
from qnetbench.policies.base import Policy
from qnetbench.policies.builtin import _REGISTRY, get_policy, register_policy
from qnetbench.tenancy import (
    ExecutionModel,
    TenantSpec,
    application_utility,
    contract_satisfaction,
    run_tenants,
)
from qnetbench.topology import LinkModel

RATE = 160.0
LINK_FIDELITY = 0.99
CLASSICAL_LATENCY = 1e-3
CLOSED_LOOP_SEEDS = 64
BASELINE_POLICIES: tuple[str, ...] = ("fifo", "fidelity_first", "edf")

_REQUEST_COUNT: dict[str, str] = {
    "distributed_gate": "reps",
    "qkd": "rounds",
    "bqc": "depth",
    "chsh": "rounds",
}

_SWITCH_TENANTS: tuple[TenantSpec, ...] = (
    TenantSpec("pv0", "position_verification", {"rounds": 96}),
    TenantSpec("pv1", "position_verification", {"rounds": 96}),
    TenantSpec("qkd0", "qkd", {"rounds": 256}),
    TenantSpec("gates", "distributed_gate", {"reps": 64, "basis": "x"}),
    TenantSpec("qkd1", "qkd", {"rounds": 256}),
)

_SWITCH_PLACEMENT: dict[str, tuple[str, str]] = {
    "pv0": ("L1", "L2"),
    "pv1": ("L1", "L2"),
    "qkd0": ("L1", "L3"),
    "gates": ("L2", "L4"),
    "qkd1": ("L3", "L4"),
}


@dataclass(frozen=True)
class Scenario:
    """One fixed multi-tenant scheduling benchmark scenario."""

    name: str
    focus: str
    seeds: int
    build: Callable[[int], tuple[list[TenantSpec], dict[str, tuple[str, str]] | None]]
    coherence: float
    closed_loop: bool


@dataclass(frozen=True)
class ScenarioScore:
    """Mean policy performance on one scenario across seeds."""

    scenario: str
    focus: str
    policy: str
    satisfaction: float
    worst_tenant: float
    utility: float
    finish: float
    seeds: int

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _paced_specs(tenants: Sequence[Tenant]) -> list[TenantSpec]:
    specs: list[TenantSpec] = []
    for index, tenant in enumerate(tenants):
        times = tuple(arrival_times(tenant))
        count_key = _REQUEST_COUNT[tenant.app]
        specs.append(
            TenantSpec(f"{tenant.app}-{index}", tenant.app, {count_key: tenant.n_requests}, times)
        )
    return specs


def _mix_builder(
    name: str,
) -> Callable[[int], tuple[list[TenantSpec], dict[str, tuple[str, str]] | None]]:
    def build(seed: int) -> tuple[list[TenantSpec], dict[str, tuple[str, str]] | None]:
        return _paced_specs(default_mixes(N_REQUESTS, seed=seed)[name]), None

    return build


def _beside_qkd(
    app: str, cfg: dict[str, object]
) -> Callable[[int], tuple[list[TenantSpec], dict[str, tuple[str, str]] | None]]:
    def build(_seed: int) -> tuple[list[TenantSpec], dict[str, tuple[str, str]] | None]:
        tenants = [TenantSpec(f"f{i}", app, dict(cfg)) for i in range(2)]
        tenants += [TenantSpec(f"bg{i}", "qkd", {"rounds": 256}) for i in range(3)]
        return tenants, None

    return build


def _switch_builder(
    _seed: int,
) -> tuple[list[TenantSpec], dict[str, tuple[str, str]] | None]:
    return list(_SWITCH_TENANTS), dict(_SWITCH_PLACEMENT)


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        "deadline_heavy",
        "distributed_gate",
        DRAWS,
        _mix_builder("deadline_heavy"),
        COHERENCE_TIME,
        False,
    ),
    Scenario(
        "fidelity_heavy",
        "bqc",
        DRAWS,
        _mix_builder("fidelity_heavy"),
        COHERENCE_TIME,
        False,
    ),
    Scenario(
        "verifiers",
        "position_verification",
        CLOSED_LOOP_SEEDS,
        _beside_qkd("position_verification", {"rounds": 96}),
        math.inf,
        True,
    ),
    Scenario(
        "gates",
        "distributed_gate",
        CLOSED_LOOP_SEEDS,
        _beside_qkd("distributed_gate", {"reps": 64, "basis": "x"}),
        0.05,
        True,
    ),
    Scenario(
        "switch",
        "position_verification",
        CLOSED_LOOP_SEEDS,
        _switch_builder,
        math.inf,
        True,
    ),
)

_BY_NAME: dict[str, Scenario] = {s.name: s for s in SCENARIOS}


def available_scenarios() -> list[str]:
    """Return the names of the canonical scheduling scenarios, in standard order."""
    return [s.name for s in SCENARIOS]


def get_scenario(name: str) -> Scenario:
    """Resolve one canonical scenario by name."""
    try:
        return _BY_NAME[name]
    except KeyError:
        known = ", ".join(available_scenarios())
        raise KeyError(f"unknown scenario {name!r}; known: {known}") from None


def load_policy(spec: str) -> Policy:
    """Resolve a registered policy name or a ``module.path:Attribute`` import spec.

    If the imported attribute is a class, it is instantiated with no arguments.
    """
    if ":" not in spec:
        return get_policy(spec)
    module_name, attr_name = spec.split(":", 1)
    if not module_name or not attr_name:
        raise ValueError(f"invalid policy spec {spec!r}; expected 'module.path:Object'")
    module = importlib.import_module(module_name)
    obj: object = module
    for part in attr_name.split("."):
        obj = getattr(obj, part)
    if isinstance(obj, type):
        obj = obj()
    if not isinstance(obj, Policy):
        raise TypeError(
            f"{spec!r} resolved to {type(obj).__name__}, which does not implement Policy "
            "(needs a `name` attribute and an `order(pending, now)` method)"
        )
    return obj


def _resolve_policy(policy: str | Policy) -> Policy:
    return load_policy(policy) if isinstance(policy, str) else policy


def score_policy(
    policy: str | Policy,
    scenario: str | Scenario,
    *,
    seeds: int | None = None,
    supply: str = "reference",
) -> ScenarioScore:
    """Evaluate `policy` on `scenario`, averaging across seeds.

    `seeds` overrides the scenario's default seed count (useful for fast smoke checks).
    """
    resolved_scenario = get_scenario(scenario) if isinstance(scenario, str) else scenario
    resolved_policy = _resolve_policy(policy)
    n_seeds = resolved_scenario.seeds if seeds is None else seeds
    if n_seeds < 1:
        raise ValueError(f"seeds must be at least 1, got {n_seeds}")

    name = resolved_policy.name
    previous = _REGISTRY.get(name)
    registered_temporarily = previous is not resolved_policy
    if registered_temporarily:
        register_policy(resolved_policy, replace=True)

    try:
        sats: list[float] = []
        worsts: list[float] = []
        utils: list[float] = []
        finishes: list[float] = []
        link = LinkModel(1.0 / RATE, LINK_FIDELITY, 0.0)
        model = (
            ExecutionModel(arrivals="closed_loop")
            if resolved_scenario.closed_loop
            else ExecutionModel()
        )
        for seed in range(n_seeds):
            tenants, placement = resolved_scenario.build(seed)
            run = run_tenants(
                tenants,
                seed=seed,
                arbitration=f"policy:{name}",
                link=link,
                classical_latency=CLASSICAL_LATENCY,
                coherence_time=resolved_scenario.coherence,
                model=model,
                supply=supply,
                placement=placement,
            )
            per_tenant = [contract_satisfaction(run.traces[t.name]) for t in tenants]
            focus_names = [t.name for t in tenants if t.app == resolved_scenario.focus]
            sats.append(statistics.fmean(per_tenant))
            worsts.append(min(per_tenant))
            utils.append(
                statistics.fmean(application_utility(run.traces[n]) for n in focus_names)
            )
            finishes.append(max(run.traces[n][-1].t for n in focus_names))
    finally:
        if registered_temporarily:
            if previous is None:
                _REGISTRY.pop(name, None)
            else:
                _REGISTRY[name] = previous

    return ScenarioScore(
        scenario=resolved_scenario.name,
        focus=resolved_scenario.focus,
        policy=name,
        satisfaction=statistics.fmean(sats),
        worst_tenant=statistics.fmean(worsts),
        utility=statistics.fmean(utils),
        finish=statistics.fmean(finishes),
        seeds=n_seeds,
    )


def score_policies(
    policies: Sequence[str | Policy],
    scenarios: Sequence[str | Scenario] | None = None,
    *,
    seeds: int | None = None,
    supply: str = "reference",
) -> list[ScenarioScore]:
    """Evaluate every policy in `policies` across `scenarios` (default: all 5)."""
    chosen_scenarios: Sequence[str | Scenario] = (
        SCENARIOS if scenarios is None else scenarios
    )
    resolved_policies = [_resolve_policy(p) for p in policies]
    out: list[ScenarioScore] = []
    for scenario in chosen_scenarios:
        for policy in resolved_policies:
            out.append(score_policy(policy, scenario, seeds=seeds, supply=supply))
    return out


def render_scores(scores: Sequence[ScenarioScore]) -> str:
    """Format `ScenarioScore` rows as a readable comparison table."""
    lines = [
        f"{'scenario':16}{'focus':24}{'policy':18}"
        f"{'satisfaction':>13}{'worst':>8}{'utility':>9}{'finish':>9}",
        "-" * 97,
    ]
    prev_scenario: str | None = None
    for row in scores:
        if prev_scenario is not None and row.scenario != prev_scenario:
            lines.append("")
        lines.append(
            f"{row.scenario:16}{row.focus:24}{row.policy:18}"
            f"{row.satisfaction:13.3f}{row.worst_tenant:8.3f}"
            f"{row.utility:9.3f}{row.finish:9.2f}"
        )
        prev_scenario = row.scenario
    return "\n".join(lines)


def scores_to_json(scores: Sequence[ScenarioScore]) -> str:
    """Serialize `ScenarioScore` rows to formatted JSON."""
    return json.dumps([s.as_dict() for s in scores], indent=2)


__all__ = [
    "BASELINE_POLICIES",
    "CLASSICAL_LATENCY",
    "CLOSED_LOOP_SEEDS",
    "LINK_FIDELITY",
    "RATE",
    "SCENARIOS",
    "Scenario",
    "ScenarioScore",
    "available_scenarios",
    "get_scenario",
    "load_policy",
    "render_scores",
    "score_policies",
    "score_policy",
    "scores_to_json",
]
