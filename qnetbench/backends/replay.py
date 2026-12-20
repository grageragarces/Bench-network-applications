"""Shared machinery for *entanglement-supply* backends.

A supply backend lets an external simulator or logged trace own the
entanglement-generation physics (delivery timing + fidelity) and replays that
supply through the verified reference engine, which runs the local quantum ops
and classical protocol. `SequenceBackend`, `NetSquidBackend`, and
`TraceFileBackend` are all subclasses of `ReplayBackend`: they only implement
`_make_supply`. This is the "adding a backend is easy" property the suite's
adoption goal depends on.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from qnetbench.api.types import NodeId
from qnetbench.backends.reference.backend import ReferenceBackend
from qnetbench.backends.reference.link import BellWeights
from qnetbench.policies.base import Policy
from qnetbench.topology import Topology


@dataclass(frozen=True)
class Supply:
    """A replayable entanglement supply between one pair of nodes.

    `inter_arrivals[i]` is the simulated-seconds gap before delivery i (the first
    is measured from the reservation/window start); `fidelities[i]` is that pair's
    delivered fidelity. `classical_latency` is the one-way classical delay.
    Optional `weights[i]` carries the exact Bell-diagonal state `(Φ+, Ψ+, Φ-, Ψ-)`.
    """

    inter_arrivals: list[float]
    fidelities: list[float]
    classical_latency: float
    weights: list[BellWeights] | None = None

    def __post_init__(self) -> None:
        if len(self.inter_arrivals) != len(self.fidelities):
            raise ValueError(
                f"inter_arrivals ({len(self.inter_arrivals)}) and fidelities "
                f"({len(self.fidelities)}) must have the same length"
            )
        if self.weights is not None and len(self.weights) != len(self.fidelities):
            raise ValueError(
                f"weights ({len(self.weights)}) and fidelities "
                f"({len(self.fidelities)}) must have the same length"
            )
        if not math.isfinite(self.classical_latency) or self.classical_latency < 0.0:
            raise ValueError(
                f"classical_latency must be finite and >= 0, got {self.classical_latency!r}"
            )

    def __len__(self) -> int:
        return len(self.fidelities)


@dataclass
class _Cursor:
    supply: Supply
    pos: int = 0


class ReplayBackend(ReferenceBackend):
    """A ReferenceBackend whose entanglement physics is replayed from a pre-generated
    per-edge `Supply`. Subclasses implement `_make_supply`."""

    def __init__(
        self,
        topology: Topology,
        seed: int,
        arbitration: str = "native",
        policy: Policy | None = None,
        *,
        loop: bool = False,
    ) -> None:
        super().__init__(topology, seed=seed, arbitration=arbitration, policy=policy)
        self._loop = loop
        # Pre-generate every edge's supply eagerly, on the caller's (main) thread,
        # before any application role thread is spawned. Some simulators keep
        # process-global state that misbehaves when driven from worker threads.
        self._cursors: dict[frozenset[str], _Cursor] = {}
        for edge in topology.links:
            node, peer = sorted(edge)
            self._cursors[edge] = _Cursor(self._make_supply(node, peer))

    def _make_supply(self, node: NodeId, peer: NodeId) -> Supply:
        raise NotImplementedError

    def _cursor_for(self, node: NodeId, peer: NodeId) -> _Cursor:
        return self._cursors[frozenset((node, peer))]

    def _classical_latency(self, src: NodeId, dst: NodeId) -> float:
        return self._cursor_for(src, dst).supply.classical_latency

    def _sample_pairs(self, node: NodeId, peer: NodeId, pairs: int) -> tuple[float, list[float]]:
        cursor = self._cursor_for(node, peer)
        supply = cursor.supply
        total = len(supply)
        if total == 0:
            raise RuntimeError(
                f"{self.backend_name} supply for {node!r}↔{peer!r} is empty (0 pairs)."
            )
        if self._loop:
            indices = [(cursor.pos + i) % total for i in range(pairs)]
            cursor.pos = (cursor.pos + pairs) % total
            latencies = [supply.inter_arrivals[i] for i in indices]
            fidelities = [supply.fidelities[i] for i in indices]
            if supply.weights is not None:
                self._last_sampled_weights = [supply.weights[i] for i in indices]
            else:
                self._last_sampled_weights = None
            return sum(latencies), fidelities

        end = cursor.pos + pairs
        if end > total:
            raise RuntimeError(
                f"{self.backend_name} supply for {node!r}↔{peer!r} exhausted: needed "
                f"{end} pairs, the supply produced {total}. Increase window_s or enable loop=True."
            )
        latencies = supply.inter_arrivals[cursor.pos : end]
        fidelities = supply.fidelities[cursor.pos : end]
        if supply.weights is not None:
            self._last_sampled_weights = list(supply.weights[cursor.pos : end])
        else:
            self._last_sampled_weights = None
        cursor.pos = end
        return sum(latencies), list(fidelities)
