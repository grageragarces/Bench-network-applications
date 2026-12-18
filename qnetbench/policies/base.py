"""The arbitration seam.

A `Policy` orders contending entanglement requests. It is consulted in `policy:<name>`
arbitration mode under multi-tenant execution (`qnetbench.tenancy`) and in the queue
model (`qnetbench.contention`).

Optional stateful hooks (called by `LinkServer`, `SwitchServer`, and `NetworkServer`):
- `reset()` runs before each concurrent run, because a registered policy object is shared
  between runs.
- `on_delivery(request, fidelity, at)` runs for each pair handed over, with the delivery time.

Optional multi-hop routing/matching hooks (called by `NetworkServer` over a `Topology`):
- `route(request, topology, busy_edges) -> Sequence[NodeId] | None`: choose a node path
  `[src, ..., dst]` for a single request given the currently busy elementary edges, or
  return `None` to defer it.
- `select(pending, topology, busy_edges, now) -> list[tuple[int, Sequence[NodeId]]]`:
  jointly choose which waiting requests to start simultaneously and along which
  edge-disjoint paths. When omitted, `NetworkServer` orders requests with `order()` and
  greedily routes each along `route()` (or the fewest-hop idle path if `route()` is also
  omitted), so every single-link policy works unchanged on multi-hop topologies.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from qnetbench.api.types import Demand, NodeId, SimTime
from qnetbench.topology import Edge, Topology

Path = Sequence[NodeId]


@dataclass(frozen=True)
class PendingRequest:
    req_id: int
    src: NodeId
    dst: NodeId
    n: int
    demand: Demand
    request_time: SimTime
    tenant: str = ""  # who asked, when several applications share a link

    def effective_deadline(self) -> float:
        """Absolute time this request must be served by, or +inf if unbounded."""
        if self.demand.deadline is not None:
            return self.demand.deadline
        if self.demand.latency_budget is not None:
            return self.request_time + self.demand.latency_budget
        return float("inf")


@runtime_checkable
class Policy(Protocol):
    name: str

    def order(self, pending: list[PendingRequest], now: SimTime) -> list[int]:
        """Return the req_ids of `pending`, most-urgent first."""
        ...


@runtime_checkable
class RoutingPolicy(Policy, Protocol):
    """A policy that also chooses paths over a multi-hop topology."""

    def route(
        self,
        request: PendingRequest,
        topology: Topology,
        busy_edges: frozenset[Edge],
    ) -> Path | None: ...


@runtime_checkable
class MatchingPolicy(Policy, Protocol):
    """A policy that jointly selects edge-disjoint `(req_id, path)` assignments."""

    def select(
        self,
        pending: list[PendingRequest],
        topology: Topology,
        busy_edges: frozenset[Edge],
        now: SimTime,
    ) -> list[tuple[int, Path]]: ...
