"""Open-loop time-windowed QKD (`streaming_qkd`) for steady-state multi-tenant contention.

Unlike fixed-round `qkd`, both roles consume entanglement continuously over a fixed
simulated time window `duration_s` (optionally paced at `target_rate_hz`) before
reconciling bases and estimating QBER. In multi-tenant contention experiments
(`run_tenants`), co-running tenants with the same `duration_s` stay active together
for the entire window rather than finishing early and changing aggregate load mid-run.

Demand signature: open-loop, steady or rate-paced, fidelity-thresholded (utility
collapses to 0 above 11% QBER). `payload` also reports `rounds` and `key_rate_hz`
for steady-state throughput and fairness comparisons.
"""

from __future__ import annotations

import math

from qnetbench.api import AppOutcome, Basis, Demand, Host, Role
from qnetbench.apps.util import cfg_int

_PEER = {"alice": "bob", "bob": "alice"}


def _cfg_pos_float(
    cfg: dict[str, object], key: str, default: float | None, *, allow_zero: bool = False
) -> float | None:
    raw = cfg.get(key, default)
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValueError(f"{key} must be a number, got {raw!r}")
    val = float(raw)
    if not math.isfinite(val) or (val < 0.0 if allow_zero else val <= 0.0):
        bound = ">= 0" if allow_zero else "> 0"
        raise ValueError(f"{key} must be finite and {bound}, got {val!r}")
    return val


class StreamingQKD:
    """Time-windowed entanglement-based QKD (E91 / BBM92) over a fixed simulated window."""

    name = "streaming_qkd"

    def __init__(
        self,
        duration_s: float = 0.25,
        min_fidelity: float = 0.9,
        qber_threshold: float = 0.11,
        target_rate_hz: float | None = None,
        max_rounds: int = 10_000,
    ) -> None:
        self.duration_s = duration_s
        self.min_fidelity = min_fidelity
        self.qber_threshold = qber_threshold
        self.target_rate_hz = target_rate_hz
        self.max_rounds = max_rounds

    def roles(self) -> list[Role]:
        return ["alice", "bob"]

    def run(self, host: Host, role: Role, cfg: dict[str, object]) -> AppOutcome:
        peer = _PEER[role]
        duration_s = _cfg_pos_float(cfg, "duration_s", self.duration_s, allow_zero=True)
        assert duration_s is not None
        target_rate_hz = _cfg_pos_float(cfg, "target_rate_hz", self.target_rate_hz)
        max_rounds = cfg_int(cfg, "max_rounds", self.max_rounds)
        if max_rounds < 0:
            raise ValueError(f"max_rounds must be >= 0, got {max_rounds}")

        epr = host.epr_socket(peer)
        cls = host.classical_socket(peer)
        demand = Demand(min_fidelity=self.min_fidelity, purpose="keep")

        bases: list[int] = []  # 0 = Z, 1 = X
        bits: list[int] = []
        round_idx = 0
        period = None if target_rate_hz is None else 1.0 / target_rate_hz

        # Both roles wake from each two-sided EPR rendezvous at the exact same simulated
        # time `host.now()` and share the deterministic pacing grid, so both exit the
        # window on the exact same round index with zero extra sync messages.
        while round_idx < max_rounds and host.now() < duration_s:
            if period is not None:
                target_t = round_idx * period
                if target_t >= duration_s:
                    break
                if host.now() < target_t:
                    host.sleep(target_t - host.now())
            handle = epr.request(1, demand)[0]
            assert handle.qubit is not None
            use_x = host.rng.random() < 0.5
            basis = Basis.X if use_x else Basis.Z
            bit = handle.qubit.measure(basis)
            host.record_measurement(basis, bit)
            bases.append(1 if use_x else 0)
            bits.append(bit)
            round_idx += 1

        rounds = len(bits)
        if rounds == 0:
            return AppOutcome(
                role=role,
                success=False,
                utility=0.0,
                payload={
                    "qber": 0.0,
                    "key_len": 0,
                    "sifted": 0,
                    "rounds": 0,
                    "duration_s": duration_s,
                    "key_rate_hz": 0.0,
                },
            )

        # Basis reconciliation (public).
        cls.send(bytes(bases))
        their_bases = list(cls.recv())
        sifted = [i for i in range(rounds) if bases[i] == their_bases[i]]

        # Public test subset (every other sifted index) for QBER estimation.
        test = [i for k, i in enumerate(sifted) if k % 2 == 0]
        keep = [i for k, i in enumerate(sifted) if k % 2 == 1]
        cls.send(bytes(bits[i] for i in test))
        their_test = list(cls.recv())
        errors = sum(1 for j, i in enumerate(test) if bits[i] != their_test[j])
        qber = errors / len(test) if test else 0.0

        key = [bits[i] for i in keep]
        success = qber <= self.qber_threshold and len(key) > 0
        utility = min(len(key) / rounds, 1.0) if success else 0.0
        key_rate_hz = len(key) / duration_s if success and duration_s > 0.0 else 0.0
        return AppOutcome(
            role=role,
            success=success,
            utility=utility,
            payload={
                "qber": qber,
                "key_len": len(key),
                "sifted": len(sifted),
                "rounds": rounds,
                "duration_s": duration_s,
                "key_rate_hz": key_rate_hz,
            },
        )
