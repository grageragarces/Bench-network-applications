"""Distributed quantum error correction (DQEC): weight-4 boundary syndrome extraction.

Two QPUs (`alice` and `bob`) each hold two data qubits of a four-qubit boundary patch
(stabilizers Z⊗Z⊗Z⊗Z and X⊗X⊗X⊗X, the [[4, 2, 2]] error-detecting code). Each QEC
cycle initializes a local Bell pair on each QPU — preparing an exact +1 eigenstate of
both stabilizers locally with zero initial entanglement — injects random single-qubit
Pauli X and Z errors with known syndrome parity, and extracts the distributed
stabilizer syndrome(s) using shared EPR ancilla pairs:

- Z⊗Z⊗Z⊗Z check: CNOT(data → ancilla) on both QPUs, Z-basis ancilla measurement;
  the XOR of the two ancilla outcomes equals the four-qubit Z parity.
- X⊗X⊗X⊗X check: CNOT(ancilla → data) on both QPUs, X-basis ancilla measurement;
  the XOR of the two ancilla outcomes equals the four-qubit X parity.

In the default ``basis="both"`` mode, each cycle requests a burst of two EPR pairs
under a hard per-cycle deadline and extracts both commuting stabilizers in the same
cycle, exercising cycle-locked multi-pair bursts, strict staleness, and sensitivity to
depolarizing, dephasing, bit-flip, and held-qubit memory noise (all four data qubits
sit in memory while awaiting the cycle's pairs). ``basis="z"`` and ``basis="x"``
isolate a single stabilizer (one EPR pair per cycle).

Utility is the fraction of QEC cycles whose extracted syndrome matches the true
injected-error syndrome (1.0 noiselessly; analytically ((1 + 2F)/3)^2 for Werner
pairs of fidelity F in ``basis="both"``, and (1 + 2F)/3 in ``basis="z"`` or ``"x"``).
"""

from __future__ import annotations

from qnetbench.api import AppOutcome, Basis, Demand, Gate, Host, Qubit, Role
from qnetbench.apps.util import cfg_choice, cfg_int

_BASES = ("both", "z", "x")
_PEER = {"alice": "bob", "bob": "alice"}


def _prepare_local_bell(host: Host) -> tuple[Qubit, Qubit]:
    """Prepare |Φ+> locally on two data qubits (+1 eigenstate of Z⊗Z and X⊗X)."""
    q0, q1 = host.qalloc(), host.qalloc()
    q0.apply(Gate.H)
    q0.cnot(q1)
    return q0, q1


class DistributedSyndrome:
    """Two-QPU weight-4 boundary stabilizer extraction benchmark."""

    name = "distributed_syndrome"

    def __init__(
        self,
        cycles: int = 16,
        basis: str = "both",
        min_fidelity: float = 0.9,
        cycle_budget: float = 0.02,
        staleness_tolerance: float = 1e-3,
    ) -> None:
        self.cycles = cycles
        self.basis = basis
        self.min_fidelity = min_fidelity
        self.cycle_budget = cycle_budget
        self.staleness_tolerance = staleness_tolerance

    def roles(self) -> list[Role]:
        return ["alice", "bob"]

    def _demand(self, host: Host) -> Demand:
        return Demand(
            min_fidelity=self.min_fidelity,
            deadline=host.now() + self.cycle_budget,
            staleness_tolerance=self.staleness_tolerance,
            purpose="keep",
        )

    def run(self, host: Host, role: Role, cfg: dict[str, object]) -> AppOutcome:
        cycles = cfg_int(cfg, "cycles", self.cycles)
        basis = cfg_choice(cfg, "basis", self.basis, _BASES)
        peer = _PEER[role]
        epr = host.epr_socket(peer)
        cls = host.classical_socket(peer)

        check_z = basis in ("both", "z")
        check_x = basis in ("both", "x")
        n_pairs = int(check_z) + int(check_x)

        my_err_z: list[int] = []
        my_err_x: list[int] = []
        measured_z: list[int] = []
        measured_x: list[int] = []

        for _ in range(cycles):
            # 1. Local half of the 4-qubit boundary patch (|+1> of Z⊗Z and X⊗X).
            d0, d1 = _prepare_local_bell(host)

            # Inject a random single-qubit Pauli error with known stabilizer flip(s):
            # X on d0 flips Z⊗Z⊗Z⊗Z; Z on d1 flips X⊗X⊗X⊗X.
            ez = int(host.rng.integers(0, 2))
            ex = int(host.rng.integers(0, 2))
            if ez:
                d0.apply(Gate.X)
            if ex:
                d1.apply(Gate.Z)
            my_err_z.append(ez)
            my_err_x.append(ex)

            # 2. Request the cycle's EPR ancilla burst under a hard cycle deadline.
            handles = epr.request(n_pairs, self._demand(host))
            ancillas: list[Qubit] = []
            for h in handles:
                assert h.qubit is not None
                ancillas.append(h.qubit)

            # 3. Extract stabilizer syndrome(s) and exchange local ancilla outcomes.
            idx = 0
            local_bits: list[int] = []
            if check_z:
                az = ancillas[idx]
                idx += 1
                d0.cnot(az)
                d1.cnot(az)
                mz = az.measure(Basis.Z)
                host.record_measurement(Basis.Z, mz)
                local_bits.append(mz)
            if check_x:
                ax = ancillas[idx]
                ax.cnot(d0)
                ax.cnot(d1)
                mx = ax.measure(Basis.X)
                host.record_measurement(Basis.X, mx)
                local_bits.append(mx)

            cls.send(bytes(local_bits))
            peer_bits = list(cls.recv()[:n_pairs])

            out_idx = 0
            if check_z:
                measured_z.append(local_bits[out_idx] ^ peer_bits[out_idx])
                out_idx += 1
            if check_x:
                measured_x.append(local_bits[out_idx] ^ peer_bits[out_idx])

            d0.free()
            d1.free()

        # Scoring reconciliation (not part of the QEC protocol).
        cls.send(bytes(my_err_z) + bytes(my_err_x))
        peer_errs = list(cls.recv())
        peer_err_z = peer_errs[:cycles]
        peer_err_x = peer_errs[cycles : 2 * cycles]

        correct = 0
        for c in range(cycles):
            ok_z = (not check_z) or (measured_z[c] == (my_err_z[c] ^ peer_err_z[c]))
            ok_x = (not check_x) or (measured_x[c] == (my_err_x[c] ^ peer_err_x[c]))
            if ok_z and ok_x:
                correct += 1

        utility = correct / cycles if cycles else 0.0
        return AppOutcome(
            role=role,
            success=correct == cycles,
            utility=utility,
            payload={"cycles": cycles, "correct": correct, "basis": basis},
        )
