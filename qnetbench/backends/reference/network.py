"""General multi-hop repeater network server with pluggable routing and matching.

Generalizes `SwitchServer` from a 2-hop star to an arbitrary `Topology` with
heterogeneous per-edge `LinkModel`s and k-hop entanglement swapping (k >= 1).

Each two-role tenant is placed on two distinct nodes `(u, v)` of `topology`. When a
request is served along a simple path `[u_0, u_1, ..., u_k]`:
- All k elementary edges are reserved and generate in parallel.
- Elementary pairs that finish before the slowest hop wait in memory and decay with
  time constant `hub_coherence / 2` (both halves of a waiting pair decohere).
- The k Bell-diagonal states compose sequentially via XOR convolution (`swap`).
- If k > 1, swapping incurs `(k - 1) * announce_delay` classical announcement latency
  before end-to-end delivery; all k elementary edges release once generation finishes.

Policies interact through three backwards-compatible levels:
1. Plain `Policy` (`order` only): requests are ordered by `order()` and greedily
   routed along the fewest-hop idle path (`topology.shortest_path`).
2. `RoutingPolicy` (`order` + `route`): each ordered request chooses its own idle path
   (or returns `None` to defer).
3. `MatchingPolicy` (`select`): jointly returns edge-disjoint `(req_id, path)` pairs to
   start simultaneously.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping, Sequence

from qnetbench.api.types import NodeId, Role
from qnetbench.backends.reference.backend import _age_fidelity
from qnetbench.backends.reference.engine import Engine
from qnetbench.backends.reference.link import (
    LinkRequest,
    MissedDeadline,
    Supply,
    validate_policy_order,
)
from qnetbench.backends.reference.switch import leg_weights, swap
from qnetbench.policies.base import Path, PendingRequest, Policy
from qnetbench.policies.routing import path_edges
from qnetbench.topology import Edge, Topology

TenantPlacement = tuple[NodeId, NodeId] | Mapping[Role, NodeId]


class NetworkServer:
    """Multi-hop entanglement-swapping server over an arbitrary `Topology`."""

    def __init__(
        self,
        engine: Engine,
        topology: Topology,
        edge_supplies: Mapping[Edge, Supply],
        placement: Mapping[str, TenantPlacement],
        *,
        policy: Policy | None = None,
        missed_deadline: MissedDeadline = "serve_late",
        announce_delay: float = 0.0,
        hub_coherence: float = math.inf,
    ) -> None:
        normalized: dict[str, tuple[NodeId, NodeId] | dict[Role, NodeId]] = {}
        for tenant, entry in placement.items():
            if isinstance(entry, tuple):
                if len(entry) != 2:
                    raise ValueError(
                        f"tenant {tenant!r} tuple placement must have 2 nodes, got {entry!r}"
                    )
                u, v = entry
                if u == v:
                    raise ValueError(
                        f"tenant {tenant!r} needs two different nodes, got {u!r} twice"
                    )
                for node in (u, v):
                    if node not in topology.nodes:
                        raise ValueError(
                            f"tenant {tenant!r} is placed on {node!r}, "
                            f"which is not in {topology.name!r}"
                        )
                # Fail fast if endpoints are disconnected in the static topology.
                topology.shortest_path(u, v)
                normalized[tenant] = (u, v)
            else:
                role_map = dict(entry)
                if len(role_map) < 2:
                    raise ValueError(
                        f"tenant {tenant!r} placement needs at least 2 roles, got {role_map!r}"
                    )
                nodes = list(role_map.values())
                if len(set(nodes)) != len(nodes):
                    raise ValueError(
                        f"tenant {tenant!r} roles must map to distinct nodes, got {role_map!r}"
                    )
                for node in nodes:
                    if node not in topology.nodes:
                        raise ValueError(
                            f"tenant {tenant!r} is placed on {node!r}, "
                            f"which is not in {topology.name!r}"
                        )
                anchor = nodes[0]
                for other in nodes[1:]:
                    topology.shortest_path(anchor, other)
                normalized[tenant] = role_map
        for edge in topology.links:
            if edge not in edge_supplies:
                raise ValueError(f"missing supply for edge {sorted(edge)} in {topology.name!r}")

        self._engine = engine
        self._topology = topology
        self._supplies = dict(edge_supplies)
        self._placement = normalized
        self._policy = policy
        self._missed_deadline = missed_deadline
        self._announce_delay = announce_delay
        self._hub_coherence = hub_coherence
        self._queue: list[LinkRequest] = []
        self._ids = itertools.count()
        self._busy: set[Edge] = set()
        self._in_flight: set[int] = set()
        self.paths_used: list[tuple[str, tuple[NodeId, ...]]] = []

    def submit(self, request: LinkRequest) -> None:
        if request.tenant not in self._placement:
            raise ValueError(
                f"tenant {request.tenant!r} has no placement on {self._topology.name!r}"
            )
        request.link_id = next(self._ids)
        self._queue.append(request)
        self._advance()

    def start(self) -> None:
        """Nothing to start: elementary links generate on demand."""

    def _endpoints(self, request: LinkRequest) -> tuple[NodeId, NodeId]:
        entry = self._placement[request.tenant]
        if isinstance(entry, tuple):
            return entry
        try:
            return (entry[request.src], entry[request.dst])
        except KeyError as exc:
            raise KeyError(
                f"role {exc.args[0]!r} of tenant {request.tenant!r} is missing from placement"
            ) from None

    def _pending(self, request: LinkRequest) -> PendingRequest:
        u, v = self._endpoints(request)
        return PendingRequest(
            req_id=request.link_id,
            src=u,
            dst=v,
            n=request.remaining,
            demand=request.demand,
            request_time=request.arrival,
            tenant=request.tenant,
        )

    def _drop_expired(self, now: float) -> None:
        if self._missed_deadline == "drop":
            for request in [r for r in self._queue if r.effective_deadline() < now]:
                self._queue.remove(request)
                request.on_dropped(request.remaining)

    def _validate_path(self, request: LinkRequest, path: Path) -> tuple[NodeId, ...]:
        nodes = tuple(path)
        u, v = self._endpoints(request)
        if len(nodes) < 2 or nodes[0] != u or nodes[-1] != v:
            raise ValueError(
                f"invalid path {nodes!r} for tenant {request.tenant!r} ({u!r} -> {v!r})"
            )
        if len(set(nodes)) != len(nodes):
            raise ValueError(f"path {nodes!r} for tenant {request.tenant!r} is not simple")
        for a, b in zip(nodes, nodes[1:], strict=False):
            if not self._topology.has_link(a, b):
                raise ValueError(
                    f"path edge ({a!r}, {b!r}) not in topology {self._topology.name!r}"
                )
            if frozenset((a, b)) in self._busy:
                raise ValueError(f"path edge ({a!r}, {b!r}) is already busy")
        return nodes

    def _advance(self) -> None:
        now = self._engine.now
        self._drop_expired(now)
        if not self._queue:
            return

        select_hook = getattr(self._policy, "select", None)
        if select_hook is not None:
            eligible = [r for r in self._queue if r.link_id not in self._in_flight]
            if not eligible:
                return
            pending = [self._pending(r) for r in eligible]
            by_id = {r.link_id: r for r in eligible}
            assignments: Sequence[tuple[int, Path]] = select_hook(
                pending, self._topology, frozenset(self._busy), now
            )
            seen_ids: set[int] = set()
            for req_id, raw_path in assignments:
                if req_id in seen_ids:
                    raise ValueError(f"policy.select returned duplicate req_id {req_id}")
                if req_id not in by_id:
                    raise KeyError(f"policy.select returned unknown req_id {req_id}")
                seen_ids.add(req_id)
                request = by_id[req_id]
                if request not in self._queue:
                    continue
                nodes = self._validate_path(request, raw_path)
                self._serve(request, nodes, now)
            return

        ordered = self._ordered(now)
        route_hook = getattr(self._policy, "route", None)
        for request in ordered:
            if request not in self._queue or request.link_id in self._in_flight:
                continue
            pending_req = self._pending(request)
            chosen_path: Path | None
            if route_hook is not None:
                chosen_path = route_hook(pending_req, self._topology, frozenset(self._busy))
            else:
                try:
                    chosen_path = self._topology.shortest_path(
                        pending_req.src, pending_req.dst, excluded_edges=self._busy
                    )
                except ValueError:
                    chosen_path = None
            if chosen_path is None:
                continue
            nodes = self._validate_path(request, chosen_path)
            self._serve(request, nodes, now)

    def _ordered(self, now: float) -> list[LinkRequest]:
        if self._policy is None or len(self._queue) <= 1:
            return list(self._queue)
        pending = [self._pending(r) for r in self._queue]
        order = self._policy.order(pending, now)
        return validate_policy_order(self._policy, self._queue, order)

    def _serve(self, request: LinkRequest, path: tuple[NodeId, ...], now: float) -> None:
        hop_pairs = list(zip(path, path[1:], strict=False))
        edges = path_edges(path)
        latencies: list[float] = []
        sampled: list[float] = []
        noises: list[str] = []
        for (a, b), edge in zip(hop_pairs, edges, strict=True):
            lat, (fid,) = self._supplies[edge](a, b, 1)
            latencies.append(lat)
            sampled.append(fid)
            noises.append(self._topology.link(a, b).noise)

        swapped_at = max(latencies)
        weights_list = [
            leg_weights(
                fid,
                _age_fidelity(fid, swapped_at - lat, self._hub_coherence / 2),
                noise,
            )
            for lat, fid, noise in zip(latencies, sampled, noises, strict=True)
        ]
        state = weights_list[0]
        for w in weights_list[1:]:
            state = swap(state, w)
        end_to_end = state[0]

        swap_announce = (len(edges) - 1) * self._announce_delay
        latency = swapped_at + swap_announce
        hook = getattr(self._policy, "on_delivery", None)
        if hook is not None:
            hook(self._pending(request), end_to_end, now + latency)

        self.paths_used.append((request.tenant, path))
        req_id = request.link_id
        request.remaining -= 1
        finished = request.remaining == 0
        if finished:
            self._queue.remove(request)
        self._busy.update(edges)
        self._in_flight.add(req_id)
        self._engine.call_later(swapped_at, lambda: self._release(edges, req_id))
        request.next_weights = [state]
        request.on_served(latency, [end_to_end], now - request.arrival, finished, 0.0)

    def _release(self, edges: tuple[Edge, ...], req_id: int) -> None:
        self._in_flight.discard(req_id)
        self._busy.difference_update(edges)
        self._advance()
