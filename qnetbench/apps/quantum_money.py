"""Wiesner conjugate-coding quantum money / unforgeable quantum tokens.

Three roles on a star topology (`holder` at the hub, `bank` and `verifier` as leaves):

1. **Minting:** For each token, `bank` prepares `token_qubits` random conjugate-coding
   states (`|0>`, `|1>`, `|+>`, `|->`) and transmits them via `qsend` to `holder`.
2. **Intentional storage:** `holder` stores all `token_qubits` simultaneously in quantum
   memory for a configurable `hold_time` (`host.sleep(hold_time)`), directly stressing
   held-qubit decoherence independent of network queueing delay.
3. **Verification:** `holder` forwards the stored qubits via `qsend` to `verifier`. Once
   `verifier` confirms receipt (`submitted` ack relayed to `bank`), `bank` releases the
   secret `(bases, bits)` record for that token; `verifier` measures every qubit in its
   prescribed basis and accepts the token iff all `token_qubits` match.

Demand signature: **long-lived quantum storage** combined with two-hop single-qubit
transmission (`bank -> holder -> verifier`, zero EPR pairs). Utility is the fraction of
tokens accepted (1.0 noiselessly; degrades with both channel fidelity and `hold_time / T2`).
"""

from __future__ import annotations

import math

from qnetbench.api import AppOutcome, Basis, Gate, Host, Qubit, Role
from qnetbench.apps.util import cfg_int


def _cfg_float(cfg: dict[str, object], key: str, default: float) -> float:
    raw = cfg.get(key, default)
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        val = float(raw)
        if not math.isfinite(val) or val < 0.0:
            raise ValueError(f"{key} must be finite and non-negative, got {val}")
        return val
    raise ValueError(f"{key} must be a non-negative number, got {raw!r}")


class QuantumMoney:
    """3-party Wiesner conjugate-coding quantum token benchmark with explicit storage."""

    name = "quantum_money"

    def __init__(
        self,
        tokens: int = 16,
        token_qubits: int = 4,
        hold_time: float = 0.01,
    ) -> None:
        self.tokens = tokens
        self.token_qubits = token_qubits
        self.hold_time = hold_time

    def roles(self) -> list[Role]:
        return ["holder", "bank", "verifier"]  # holder = hub with links to bank and verifier

    def run(self, host: Host, role: Role, cfg: dict[str, object]) -> AppOutcome:
        tokens = cfg_int(cfg, "tokens", self.tokens)
        token_qubits = cfg_int(cfg, "token_qubits", self.token_qubits)
        hold_time = _cfg_float(cfg, "hold_time", self.hold_time)
        if role == "bank":
            return self._bank(host, tokens, token_qubits)
        if role == "holder":
            return self._holder(host, tokens, token_qubits, hold_time)
        return self._verifier(host, tokens, token_qubits)

    def _bank(self, host: Host, tokens: int, token_qubits: int) -> AppOutcome:
        cls = host.classical_socket("holder")
        for _ in range(tokens):
            bits = [int(host.rng.integers(0, 2)) for _ in range(token_qubits)]
            bases = [int(host.rng.integers(0, 2)) for _ in range(token_qubits)]  # 0=Z, 1=X
            for bit, use_x in zip(bits, bases, strict=True):
                q = host.qalloc()
                if bit:
                    q.apply(Gate.X)
                if use_x:
                    q.apply(Gate.H)
                host.qsend("holder", q)
            # Only release the secret record once the verifier has received the token.
            cls.recv()
            cls.send(bytes(bases) + bytes(bits))

        tally = cls.recv()
        accepted = (tally[0] << 8) | tally[1]
        return _outcome("bank", accepted, tokens, token_qubits)

    def _holder(
        self, host: Host, tokens: int, token_qubits: int, hold_time: float
    ) -> AppOutcome:
        cls_bank = host.classical_socket("bank")
        cls_ver = host.classical_socket("verifier")
        for _ in range(tokens):
            stored: list[Qubit] = [host.qrecv("bank") for _ in range(token_qubits)]
            if hold_time > 0.0:
                host.sleep(hold_time)
            for q in stored:
                host.qsend("verifier", q)
            # Relay submission ack to bank and secret verification record to verifier.
            cls_bank.send(cls_ver.recv())
            cls_ver.send(cls_bank.recv())

        tally = cls_ver.recv()
        cls_bank.send(tally)
        accepted = (tally[0] << 8) | tally[1]
        return _outcome("holder", accepted, tokens, token_qubits)

    def _verifier(self, host: Host, tokens: int, token_qubits: int) -> AppOutcome:
        cls = host.classical_socket("holder")
        accepted = 0
        for _ in range(tokens):
            qubits = [host.qrecv("holder") for _ in range(token_qubits)]
            cls.send(b"\x01")  # confirm receipt before bank releases secret bases/bits
            secret = cls.recv()
            bases = list(secret[:token_qubits])
            bits = list(secret[token_qubits : 2 * token_qubits])

            ok = True
            for q, use_x, expected in zip(qubits, bases, bits, strict=True):
                basis = Basis.X if use_x else Basis.Z
                outcome = q.measure(basis)
                host.record_measurement(basis, outcome)
                if outcome != expected:
                    ok = False
            if ok:
                accepted += 1

        cls.send(bytes([accepted >> 8, accepted & 0xFF]))
        return _outcome("verifier", accepted, tokens, token_qubits)


def _outcome(role: Role, accepted: int, tokens: int, token_qubits: int) -> AppOutcome:
    return AppOutcome(
        role=role,
        success=accepted == tokens,
        utility=accepted / tokens if tokens else 0.0,
        payload={"tokens": tokens, "accepted": accepted, "token_qubits": token_qubits},
    )
