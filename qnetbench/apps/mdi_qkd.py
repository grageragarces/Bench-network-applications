"""Measurement-Device-Independent QKD (MDI-QKD) over an untrusted central relay.

Three nodes on a star topology (`charlie` at the hub, `alice` and `bob` as leaves).
Unlike prepare-and-measure BB84 (unidirectional `qsend`) or repeater-swapped
`multihop_qkd` (entanglement distribution), both `alice` and `bob` independently
prepare random BB84 states and transmit them via `qsend` to the untrusted relay
`charlie`. Each round `charlie` performs a Bell-state measurement (BSM) on the two
incoming qubits and broadcasts the 2-bit outcome `(m_z, m_x)`:

- When Alice and Bob both chose the Z basis, `m_x` equals `a ⊕ b` (so Bob flips his
  bit on Ψ±, where `m_x == 1`).
- When both chose the X basis, `m_z` equals `a ⊕ b` (so Bob flips his bit on Φ−/Ψ−,
  where `m_z == 1`).

Demand signature: **convergent multi-sender single-qubit transmission** (`2` qubits
transmitted per round into a central relay, zero EPR pairs) with per-round classical
BSM heralding and fidelity-thresholded utility that compounds both arms' channel noise
(analytically QBER(F) = 2 e (1 - e) with e = 2(1 - F)/3 for depolarizing links).

`charlie` is untrusted and never learns the key, so it sets `scores=False`.
"""

from __future__ import annotations

from qnetbench.api import AppOutcome, Basis, Gate, Host, Role
from qnetbench.apps.util import cfg_int


class MDIQKD:
    """3-party Measurement-Device-Independent QKD with an untrusted BSM relay."""

    name = "mdi_qkd"

    def __init__(self, rounds: int = 256, qber_threshold: float = 0.11) -> None:
        self.rounds = rounds
        self.qber_threshold = qber_threshold

    def roles(self) -> list[Role]:
        return ["charlie", "alice", "bob"]  # charlie = untrusted BSM hub (role[0])

    def run(self, host: Host, role: Role, cfg: dict[str, object]) -> AppOutcome:
        rounds = cfg_int(cfg, "rounds", self.rounds)
        if role == "charlie":
            return self._relay(host, rounds)
        return self._sender(host, role, rounds)

    def _relay(self, host: Host, rounds: int) -> AppOutcome:
        cls_a = host.classical_socket("alice")
        cls_b = host.classical_socket("bob")

        for _ in range(rounds):
            qa = host.qrecv("alice")
            qb = host.qrecv("bob")
            qa.cnot(qb)
            qa.apply(Gate.H)
            mz = qa.measure(Basis.Z)
            mx = qb.measure(Basis.Z)
            host.record_measurement(Basis.Z, mz)
            host.record_measurement(Basis.Z, mx)
            announcement = bytes([mz, mx])
            cls_a.send(announcement)
            cls_b.send(announcement)

        # Public classical reconciliation relayed through the hub.
        cls_b.send(cls_a.recv())  # alice's bases -> bob
        cls_a.send(cls_b.recv())  # bob's bases -> alice
        cls_b.send(cls_a.recv())  # alice's test bits -> bob
        cls_a.send(cls_b.recv())  # bob's test bits -> alice

        return AppOutcome(
            role="charlie",
            success=True,
            utility=0.0,
            scores=False,
            payload={"rounds": rounds},
        )

    def _sender(self, host: Host, role: Role, rounds: int) -> AppOutcome:
        cls = host.classical_socket("charlie")
        bases: list[int] = []  # 0 = Z, 1 = X
        bits: list[int] = []
        bsm_z: list[int] = []
        bsm_x: list[int] = []

        for _ in range(rounds):
            bit = int(host.rng.integers(0, 2))
            use_x = host.rng.random() < 0.5
            qubit = host.qalloc()
            if bit:
                qubit.apply(Gate.X)
            if use_x:
                qubit.apply(Gate.H)
            host.qsend("charlie", qubit)
            mz, mx = cls.recv()[:2]
            bits.append(bit)
            bases.append(1 if use_x else 0)
            bsm_z.append(mz)
            bsm_x.append(mx)

        # Sifting via Charlie's classical relay.
        if role == "alice":
            cls.send(bytes(bases))
            their_bases = list(cls.recv())
        else:
            their_bases = list(cls.recv())
            cls.send(bytes(bases))

        sifted = [i for i in range(rounds) if bases[i] == their_bases[i]]
        # Bob applies the MDI-QKD bit flip determined by the BSM outcome and basis:
        # Z basis -> flip on m_x == 1 (Ψ±); X basis -> flip on m_z == 1 (Φ-/Ψ-).
        if role == "bob":
            sifted_bits = [
                bits[i] ^ (bsm_z[i] if bases[i] else bsm_x[i]) for i in sifted
            ]
        else:
            sifted_bits = [bits[i] for i in sifted]

        test = [k for k in range(len(sifted_bits)) if k % 2 == 0]
        keep = [k for k in range(len(sifted_bits)) if k % 2 == 1]

        if role == "alice":
            cls.send(bytes(sifted_bits[k] for k in test))
            their_test = list(cls.recv())
        else:
            their_test = list(cls.recv())
            cls.send(bytes(sifted_bits[k] for k in test))

        errors = sum(1 for j, k in enumerate(test) if sifted_bits[k] != their_test[j])
        qber = errors / len(test) if test else 0.0
        key = [sifted_bits[k] for k in keep]
        success = qber <= self.qber_threshold and len(key) > 0
        utility = min(len(key) / rounds, 1.0) if success and rounds else 0.0
        return AppOutcome(
            role=role,
            success=success,
            utility=utility,
            payload={"qber": qber, "key_len": len(key), "sifted": len(sifted)},
        )
