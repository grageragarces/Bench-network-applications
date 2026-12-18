"""Multi-hop routing and edge-disjoint matching policies.

All three policies satisfy `Policy` (so they work on single links too) and implement
the optional `route()` / `select()` hooks consulted by `NetworkServer`.
"""

from __future__ import annotations

from collections.abc import Sequence

from qnetbench.api.types import NodeId, SimTime
from qnetbench.policies.base import Path, PendingRequest, Policy
from qnetbench.topology import Edge, LinkModel, Topology

_Weights = tuple[float, float, float, float]


def path_edges(path: Sequence[NodeId]) -> tuple[Edge, ...]:
    """Return the elementary undirected edges along a node path `[u0, u1, ..., uk]`."""
    return tuple(frozenset((a, b)) for a, b in zip(path, path[1:], strict=False))


def _link_weights(link: LinkModel) -> _Weights:
    f = link.link_fidelity
    if link.noise == "dephasing":
        return (f, 0.0, 1.0 - f, 0.0)
    if link.noise == "bit_flip":
        return (f, 1.0 - f, 0.0, 0.0)
    rest = (1.0 - f) / 3.0
    return (f, rest, rest, rest)


def _compose(a: _Weights, b: _Weights) -> _Weights:
    out = [0.0, 0.0, 0.0, 0.0]
    for i, wa in enumerate(a):
        for j, wb in enumerate(b):
            out[i ^ j] += wa * wb
    return (out[0], out[1], out[2], out[3])


def expected_path_fidelity(path: Sequence[NodeId], topology: Topology) -> float:
    """End-to-end Bell-diagonal fidelity obtained by swapping all elementary links on `path`."""
    if len(path) < 2:
        return 1.0
    acc = _link_weights(topology.link(path[0], path[1]))
    for a, b in zip(path[1:], path[2:], strict=False):
        acc = _compose(acc, _link_weights(topology.link(a, b)))
    return acc[0]


def expected_path_latency(path: Sequence[NodeId], topology: Topology) -> float:
    """Maximum mean elementary-link latency along `path` (parallel generation bottleneck)."""
    if len(path) < 2:
        return 0.0
    return max(topology.link(a, b).attempt_latency for a, b in zip(path, path[1:], strict=False))


class ShortestPathRouting:
    """Greedy fewest-hop routing: orders by `order_policy` (default FIFO) and picks the
    fewest-hop idle path for each request."""

    name = "shortest_path"

    def __init__(self, order_policy: Policy | None = None, *, name: str | None = None) -> None:
        self._order_policy = order_policy
        if name is not None:
            self.name = name

    def order(self, pending: list[PendingRequest], now: SimTime) -> list[int]:
        if self._order_policy is not None:
            return self._order_policy.order(pending, now)
        return [p.req_id for p in sorted(pending, key=lambda p: (p.request_time, p.req_id))]

    def route(
        self,
        request: PendingRequest,
        topology: Topology,
        busy_edges: frozenset[Edge],
    ) -> Path | None:
        try:
            return topology.shortest_path(request.src, request.dst, excluded_edges=busy_edges)
        except ValueError:
            return None


class FidelityAwareRouting:
    """Choose the idle simple path maximizing expected end-to-end swapped fidelity.

    Orders waiting requests by highest `min_fidelity` first (ties by arrival time), then
    picks the idle path with highest `expected_path_fidelity`, breaking ties by fewest hops
    and lexicographic node order.
    """

    name = "fidelity_aware"

    def __init__(
        self,
        *,
        max_hops: int | None = None,
        max_detour: int = 3,
        max_paths: int = 64,
    ) -> None:
        self._max_hops = max_hops
        self._max_detour = max_detour
        self._max_paths = max_paths

    def order(self, pending: list[PendingRequest], now: SimTime) -> list[int]:
        def key(p: PendingRequest) -> tuple[float, float, int]:
            return (-p.demand.min_fidelity, p.request_time, p.req_id)

        return [p.req_id for p in sorted(pending, key=key)]

    def route(
        self,
        request: PendingRequest,
        topology: Topology,
        busy_edges: frozenset[Edge],
    ) -> Path | None:
        hop_cap = self._max_hops
        if hop_cap is None:
            try:
                min_hops = (
                    len(topology.shortest_path(request.src, request.dst, excluded_edges=busy_edges))
                    - 1
                )
            except ValueError:
                return None
            hop_cap = min_hops + self._max_detour
        candidates = topology.all_simple_paths(
            request.src,
            request.dst,
            max_hops=hop_cap,
            excluded_edges=busy_edges,
            max_paths=self._max_paths,
        )
        if not candidates:
            return None
        return min(
            candidates,
            key=lambda p: (-round(expected_path_fidelity(p, topology), 12), len(p), p),
        )


class MaxEdgeDisjointRouting:
    """Joint matching/routing policy maximizing the number of simultaneously served requests.

    Uses `select()` to find a maximum-cardinality edge-disjoint assignment of waiting
    requests onto idle paths, breaking ties by total path hops (shorter preferred) and
    earliest request time. For large queues (>12 pending requests) falls back to shortest-path
    packing so runtime stays bounded.
    """

    name = "max_matching"

    def __init__(
        self,
        *,
        max_hops: int | None = None,
        max_detour: int = 2,
        max_paths_per_request: int = 4,
    ) -> None:
        self._max_hops = max_hops
        self._max_detour = max_detour
        self._max_paths = max_paths_per_request

    def order(self, pending: list[PendingRequest], now: SimTime) -> list[int]:
        return [p.req_id for p in sorted(pending, key=lambda p: (p.request_time, p.req_id))]

    def select(
        self,
        pending: list[PendingRequest],
        topology: Topology,
        busy_edges: frozenset[Edge],
        now: SimTime,
    ) -> list[tuple[int, Path]]:
        ordered = sorted(pending, key=lambda p: (p.request_time, p.req_id))
        candidates: list[tuple[PendingRequest, list[tuple[list[NodeId], frozenset[Edge]]]]] = []
        for req in ordered:
            hop_cap = self._max_hops
            if hop_cap is None:
                try:
                    min_hops = (
                        len(topology.shortest_path(req.src, req.dst, excluded_edges=busy_edges)) - 1
                    )
                except ValueError:
                    continue
                hop_cap = min_hops + self._max_detour
            paths = topology.all_simple_paths(
                req.src,
                req.dst,
                max_hops=hop_cap,
                excluded_edges=busy_edges,
                max_paths=self._max_paths,
            )
            if paths:
                candidates.append((req, [(p, frozenset(path_edges(p))) for p in paths]))

        if not candidates:
            return []

        if len(candidates) > 12:
            # Greedy shortest-path packing for large queues.
            used: set[Edge] = set(busy_edges)
            chosen: list[tuple[int, Path]] = []
            by_shortest = sorted(
                candidates, key=lambda item: (len(item[1][0][0]), item[0].request_time)
            )
            for req, opts in by_shortest:
                for path, edges in opts:
                    if not (edges & used):
                        used.update(edges)
                        chosen.append((req.req_id, path))
                        break
            return chosen

        # Exact backtracking search for maximum simultaneous edge-disjoint paths.
        best: list[tuple[int, list[NodeId]]] = []
        best_key: tuple[int, int, float] = (0, 0, 0.0)  # (count, -total_hops, -sum_arrival)
        current: list[tuple[int, list[NodeId]]] = []

        def search(idx: int, used_edges: set[Edge], hops: int, arrival_sum: float) -> None:
            nonlocal best, best_key
            remaining = len(candidates) - idx
            if len(current) + remaining < best_key[0]:
                return
            if idx == len(candidates):
                score = (len(current), -hops, -arrival_sum)
                if score > best_key:
                    best_key = score
                    best = list(current)
                return

            req, opts = candidates[idx]
            for path, edges in opts:
                if not (edges & used_edges):
                    used_edges.update(edges)
                    current.append((req.req_id, path))
                    search(
                        idx + 1,
                        used_edges,
                        hops + len(path) - 1,
                        arrival_sum + req.request_time,
                    )
                    current.pop()
                    used_edges.difference_update(edges)
            search(idx + 1, used_edges, hops, arrival_sum)

        search(0, set(busy_edges), 0, 0.0)
        return [(req_id, path) for req_id, path in best]
