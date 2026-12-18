"""Entanglement-based Quantum Digital Signatures (QDS) with symmetrization and forwarding.

Three roles on a star topology (`signer` at the hub, `recipient` and `forwarder` as
leaves). Each signed-message round executes all three canonical QDS phases:

1. **Distribution (quantum):** `signer` shares one EPR pair with `recipient` and one
   with `forwarder`, measures both halves in random BB84 bases (`Z` or `X`), and
   announces the bases so both leaves extract correlated signature bits.
2. **Symmetrization (classical):** To prevent repudiation by a dishonest signer,
   `recipient` and `forwarder` randomly swap half of their signature elements over
   the authenticated classical channel (relayed through the hub).
3. **Messaging, Forwarding & Verification (classical):** `signer` sends the message and
   classical signature key to `recipient`, who verifies against its symmetrized entry
   and forwards the signed message to `forwarder`; `forwarder` verifies and returns a
   signed-receipt acknowledgement.

Demand signature: **highest classical-to-quantum coupling in the suite** (~5.5 classical
messages per entangled pair, more than double `dqc_ghz4`'s 2.33), 3-party entanglement
distribution, and thresholded signature-verification utility (collapses to 0 if the
joint mismatch rate exceeds `mismatch_threshold`).
"""

from __future__ import annotations

from qnetbench.api import AppOutcome, Basis, Demand, Host, Role
from qnetbench.apps.util import cfg_int


class QuantumDigitalSignatures:
    """3-party entanglement-based QDS benchmark with high classical coupling."""

    name = "quantum_digital_signatures"

    def __init__(
        self,
        rounds: int = 32,
        min_fidelity: float = 0.85,
        mismatch_threshold: float = 0.25,
    ) -> None:
        self.rounds = rounds
        self.min_fidelity = min_fidelity
        self.mismatch_threshold = mismatch_threshold

    def roles(self) -> list[Role]:
        return ["signer", "recipient", "forwarder"]  # signer = hub (role[0])

    def _demand(self) -> Demand:
        return Demand(min_fidelity=self.min_fidelity, purpose="keep")

    def run(self, host: Host, role: Role, cfg: dict[str, object]) -> AppOutcome:
        rounds = cfg_int(cfg, "rounds", self.rounds)
        if role == "signer":
            return self._signer(host, rounds)
        if role == "recipient":
            return self._recipient(host, rounds)
        return self._forwarder(host, rounds)

    def _signer(self, host: Host, rounds: int) -> AppOutcome:
        epr_r = host.epr_socket("recipient")
        epr_f = host.epr_socket("forwarder")
        cls_r = host.classical_socket("recipient")
        cls_f = host.classical_socket("forwarder")

        accepted = 0
        for _ in range(rounds):
            # 1. Distribution: 1 EPR pair with recipient, 1 with forwarder.
            qr = epr_r.request(1, self._demand())[0].qubit
            qf = epr_f.request(1, self._demand())[0].qubit
            assert qr is not None and qf is not None

            br = int(host.rng.integers(0, 2))  # 0=Z, 1=X
            bf = int(host.rng.integers(0, 2))
            basis_r = Basis.X if br else Basis.Z
            basis_f = Basis.X if bf else Basis.Z
            sr = qr.measure(basis_r)
            sf = qf.measure(basis_f)
            host.record_measurement(basis_r, sr)
            host.record_measurement(basis_f, sf)
            cls_r.send(bytes([br]))
            cls_f.send(bytes([bf]))

            # 2. Relay symmetrization exchange between recipient and forwarder.
            cls_f.send(cls_r.recv())
            cls_r.send(cls_f.recv())

            # 3. Sign message bit m and send signature (m, sr, sf) to recipient.
            msg = int(host.rng.integers(0, 2))
            cls_r.send(bytes([msg, sr, sf]))

            # 4. Relay forwarded signed message to forwarder and receipt back to recipient.
            cls_f.send(cls_r.recv())
            receipt = cls_f.recv()
            cls_r.send(receipt)
            if receipt[0]:
                accepted += 1

        return _outcome("signer", accepted, rounds, self.mismatch_threshold)

    def _recipient(self, host: Host, rounds: int) -> AppOutcome:
        epr = host.epr_socket("signer")
        cls = host.classical_socket("signer")

        accepted = 0
        for _ in range(rounds):
            q = epr.request(1, self._demand())[0].qubit
            assert q is not None
            br = cls.recv()[0]
            basis = Basis.X if br else Basis.Z
            yr = q.measure(basis)
            host.record_measurement(basis, yr)

            # Symmetrization: randomly decide whether to swap key slot with forwarder.
            swap_slot = int(host.rng.integers(0, 2))
            cls.send(bytes([swap_slot, yr if swap_slot else 0]))
            yf_swapped = cls.recv()[0]
            held_bit = yf_swapped if swap_slot else yr
            from_forwarder = bool(swap_slot)

            # Receive signed message from signer, check, and forward to forwarder.
            msg, sr, sf = cls.recv()[:3]
            expected = sf if from_forwarder else sr
            r_ok = int(held_bit == expected)
            cls.send(bytes([msg, sr, sf, r_ok]))
            joint_ok = cls.recv()[0]
            if joint_ok:
                accepted += 1

        return _outcome("recipient", accepted, rounds, self.mismatch_threshold)

    def _forwarder(self, host: Host, rounds: int) -> AppOutcome:
        epr = host.epr_socket("signer")
        cls = host.classical_socket("signer")

        accepted = 0
        for _ in range(rounds):
            q = epr.request(1, self._demand())[0].qubit
            assert q is not None
            bf = cls.recv()[0]
            basis = Basis.X if bf else Basis.Z
            yf = q.measure(basis)
            host.record_measurement(basis, yf)

            # Symmetrization response.
            swap_slot, yr_swapped = cls.recv()[:2]
            cls.send(bytes([yf if swap_slot else 0]))
            held_bit = yr_swapped if swap_slot else yf
            from_recipient = bool(swap_slot)

            # Verify forwarded signature and return joint accept/reject receipt.
            _msg, sr, sf, r_ok = cls.recv()[:4]
            expected = sr if from_recipient else sf
            f_ok = int(held_bit == expected)
            joint_ok = 1 if (r_ok and f_ok) else 0
            cls.send(bytes([joint_ok]))
            if joint_ok:
                accepted += 1

        return _outcome("forwarder", accepted, rounds, self.mismatch_threshold)


def _outcome(role: Role, accepted: int, rounds: int, mismatch_threshold: float) -> AppOutcome:
    mismatch_rate = 1.0 - (accepted / rounds) if rounds else 0.0
    success = rounds > 0 and mismatch_rate <= mismatch_threshold
    utility = (accepted / rounds) if success and rounds else 0.0
    return AppOutcome(
        role=role,
        success=success,
        utility=utility,
        payload={
            "rounds": rounds,
            "accepted": accepted,
            "mismatch_rate": mismatch_rate,
        },
    )
