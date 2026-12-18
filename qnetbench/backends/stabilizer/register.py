"""Clifford / stabilizer quantum register backed by Stim.

Implements the same `StateRegister` protocol as the pure-NumPy statevector
`Register`, in O(n^2) memory and O(n) gate cost instead of O(2^n). This lets
Clifford benchmarks — QKD, multipartite GHZ protocols, distributed syndrome
extraction, and large-scale Clifford DQC (`dqc_ghz64`, `dqc_graph64`, ...) —
scale to hundreds of live qubits. Non-Clifford gates (such as `T` or arbitrary
rotations) raise `ValueError`.
"""

from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np
import stim

from qnetbench.backends.reference.qstate import MemoryNoise, _Memory

_HALF_PI = math.pi / 2.0
_ANGLE_TOL = 1e-9


def _quarter_turns(name: str, params: tuple[float, ...]) -> int:
    """Return `theta / (pi/2)` mod 4 if `theta` is a Clifford multiple of pi/2."""
    if len(params) != 1:
        raise ValueError(f"gate {name!r} expects 1 angle parameter, got {params!r}")
    theta = float(params[0])
    if not math.isfinite(theta):
        raise ValueError(f"gate {name}({theta}) has non-finite angle")
    turns = round(theta / _HALF_PI)
    if not math.isclose(theta, turns * _HALF_PI, abs_tol=_ANGLE_TOL):
        raise ValueError(
            f"gate {name}({theta}) is not Clifford and cannot run on the 'stabilizer' backend"
        )
    return turns % 4


class StabilizerRegister:
    """A growable global Clifford register backed by `stim.TableauSimulator`."""

    def __init__(self, rng: np.random.Generator) -> None:
        self._rng = rng
        sim_seed = int(rng.integers(0, 2**63 - 1))
        self._sim = stim.TableauSimulator(seed=sim_seed)
        self._next_id = 0
        self._next_slot = 0
        self._qid_to_slot: dict[int, int] = {}
        self._free_slots: list[int] = []
        self._memory: _Memory | None = None

    # --- memory: mirrors `Register` identically ------------------------------

    def enable_memory(
        self,
        clock: Callable[[], float],
        coherence_time: float,
        noise: MemoryNoise,
        rng: np.random.Generator,
    ) -> None:
        """Make stored qubits decay with per-qubit time constant `coherence_time`."""
        self._memory = _Memory(clock, coherence_time, noise, rng)

    def stamp(self, qid: int, when: float, node: str) -> None:
        if self._memory is not None:
            self._memory.last[qid] = when
            self._memory.owner[qid] = node

    def reassign(self, qid: int, node: str) -> None:
        if self._memory is not None:
            self._memory.owner[qid] = node

    def pause(self, node: str, duration: float) -> None:
        if self._memory is not None:
            for qid, holder in self._memory.owner.items():
                if holder == node and qid in self._qid_to_slot:
                    self._memory.last[qid] += duration

    def aged_fidelity(self, fidelity: float, age: float) -> float:
        memory = self._memory
        if memory is None or age <= 0.0 or math.isinf(memory.coherence_time):
            return fidelity
        survival = math.exp(-2.0 * age / memory.coherence_time)
        weight = (4.0 * fidelity - 1.0) / 3.0
        if memory.noise == "dephasing":
            return fidelity - (1.0 - survival) / 2.0 * weight
        return (1.0 + 3.0 * weight * survival) / 4.0

    def settle(self, qid: int) -> None:
        memory = self._memory
        if memory is None or math.isinf(memory.coherence_time):
            return
        now = memory.clock()
        elapsed = now - memory.last.get(qid, now)
        memory.last[qid] = max(now, memory.last.get(qid, now))
        if elapsed <= 0.0:
            return
        survival = math.exp(-elapsed / memory.coherence_time)
        slot = self._slot(qid)
        if memory.noise == "dephasing":
            if memory.rng.random() < (1.0 - survival) / 2.0:
                self._sim.z(slot)
        elif memory.rng.random() >= survival:
            self._apply_pauli(slot, int(memory.rng.integers(0, 4)))

    # --- register operations -------------------------------------------------

    @property
    def n(self) -> int:
        return len(self._qid_to_slot)

    def _slot(self, qid: int) -> int:
        try:
            return self._qid_to_slot[qid]
        except KeyError:
            raise ValueError(f"qubit {qid} is not live (already measured or freed)") from None

    def _apply_pauli(self, slot: int, idx: int) -> None:
        if idx == 1:
            self._sim.x(slot)
        elif idx == 2:
            self._sim.y(slot)
        elif idx == 3:
            self._sim.z(slot)

    def alloc(self) -> int:
        """Allocate a fresh |0> qubit; returns its unique id."""
        qid = self._next_id
        self._next_id += 1
        if self._free_slots:
            slot = self._free_slots.pop()
        else:
            slot = self._next_slot
            self._next_slot += 1
        self._qid_to_slot[qid] = slot
        return qid

    def apply_gate(self, qid: int, name: str, params: tuple[float, ...] = ()) -> None:
        slot = self._slot(qid)
        if name == "I":
            return
        if name == "X":
            self._sim.x(slot)
            return
        if name == "Y":
            self._sim.y(slot)
            return
        if name == "Z":
            self._sim.z(slot)
            return
        if name == "H":
            self._sim.h(slot)
            return
        if name == "S":
            self._sim.s(slot)
            return
        if name == "T":
            raise ValueError("gate 'T' is not Clifford and cannot run on the 'stabilizer' backend")
        if name == "RX":
            k = _quarter_turns(name, params)
            if k == 1:
                self._sim.sqrt_x(slot)
            elif k == 2:
                self._sim.x(slot)
            elif k == 3:
                self._sim.sqrt_x_dag(slot)
            return
        if name == "RY":
            k = _quarter_turns(name, params)
            if k == 1:
                self._sim.sqrt_y(slot)
            elif k == 2:
                self._sim.y(slot)
            elif k == 3:
                self._sim.sqrt_y_dag(slot)
            return
        if name == "RZ":
            k = _quarter_turns(name, params)
            if k == 1:
                self._sim.s(slot)
            elif k == 2:
                self._sim.z(slot)
            elif k == 3:
                self._sim.s_dag(slot)
            return
        raise ValueError(f"unknown gate {name!r}")

    def cnot(self, control: int, target: int) -> None:
        if control == target:
            raise ValueError("control and target must be distinct qubits")
        self._sim.cnot(self._slot(control), self._slot(target))

    def cz(self, control: int, target: int) -> None:
        if control == target:
            raise ValueError("control and target must be distinct qubits")
        self._sim.cz(self._slot(control), self._slot(target))

    def measure(self, qid: int, basis: str = "Z") -> int:
        """Destructively measure `qid` in X, Y, or Z, then recycle its Stim slot."""
        slot = self._slot(qid)
        if basis == "X":
            self._sim.h(slot)
        elif basis == "Y":
            self._sim.s_dag(slot)
            self._sim.h(slot)
        elif basis != "Z":
            raise ValueError(f"unknown basis {basis!r}")
        outcome = int(self._sim.measure(slot))
        # Reset the disentangled slot deterministically back to |0> before reuse.
        if outcome:
            self._sim.x(slot)
        del self._qid_to_slot[qid]
        if self._memory is not None:
            self._memory.last.pop(qid, None)
            self._memory.owner.pop(qid, None)
        self._free_slots.append(slot)
        return outcome

    def free(self, qid: int) -> None:
        """Discard a qubit by measuring it out (result ignored)."""
        self.measure(qid, "Z")

    def depolarize(self, qid: int, fidelity: float) -> None:
        slot = self._slot(qid)
        if fidelity < 1.0 and self._rng.random() >= fidelity:
            self._apply_pauli(slot, int(self._rng.integers(1, 4)))

    def make_bell_pair(
        self, fidelity: float, weights: tuple[float, float, float, float] | None = None
    ) -> tuple[int, int]:
        a, b = self.alloc(), self.alloc()
        sa, sb = self._slot(a), self._slot(b)
        self._sim.h(sa)
        self._sim.cnot(sa, sb)
        if weights is not None:
            arr = np.asarray(weights, dtype=float)
            total = float(arr.sum())
            if arr.shape != (4,) or not np.all(np.isfinite(arr)) or np.any(arr < 0.0) or total <= 0:
                raise ValueError(
                    "Bell weights must be 4 finite non-negative numbers with positive sum, "
                    f"got {weights!r}"
                )
            k = int(self._rng.choice(4, p=arr / total))
            if k == 1:
                self._sim.x(sb)
            elif k == 2:
                self._sim.z(sb)
            elif k == 3:
                self._sim.y(sb)
            return a, b
        p = (4.0 * fidelity - 1.0) / 3.0
        p = min(max(p, 0.0), 1.0)
        if self._rng.random() >= p:
            self._apply_pauli(sb, int(self._rng.integers(0, 4)))
        return a, b
