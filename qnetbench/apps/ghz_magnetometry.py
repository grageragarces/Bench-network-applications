"""4-party GHZ magnetometry (Heisenberg-scaled distributed phase estimation).

Four spatially separated quantum sensors (`hub`, `sensor1`, `sensor2`, `sensor3`)
share a 4-party GHZ state fused from three elementary EPR pairs on a star topology.
Every sensor experiences the same unknown magnetic-field phase `theta` (`RZ(theta)`)
and measures its qubit in the X basis. On an ideal 4-qubit GHZ state, the collective
phase is amplified by N = 4:

    (|0000> + |1111>) / sqrt(2)  -->  (|0000> + exp(i 4 theta) |1111>) / sqrt(2)

so the 4-party X-parity expectation is <X^4> = cos(4 * theta). Unlike 2-party
`clock_sync`, any bit- or phase-flip error on any of the three elementary links or
four held qubits flips the parity, giving steep fidelity and held-qubit dephasing
sensitivity.

Demand signature: 4-party multipartite sensing (3 EPR pairs fused per probe),
X-basis parity readout maximally sensitive to both link infidelity and memory
dephasing. Utility is the phase-estimation accuracy in [0, 1].
"""

from __future__ import annotations

import math

from qnetbench.api import AppOutcome, Basis, Demand, Gate, Host, Role
from qnetbench.apps.util import cfg_float, cfg_int

_SENSORS = ("sensor1", "sensor2", "sensor3")
_N_PARTIES = 4
_MAX_PHASE = math.pi / _N_PARTIES  # unambiguous GHZ fringe [0, pi/4]


class GHZMagnetometry:
    """4-party Heisenberg-scaled GHZ phase-estimation benchmark."""

    name = "ghz_magnetometry"

    def __init__(
        self,
        rounds: int = 128,
        phase: float = math.pi / 12.0,  # 4 * phase = pi/3 (well inside [0, pi])
        min_fidelity: float = 0.9,
        tolerance: float = 0.05,
    ) -> None:
        self.rounds = rounds
        self.phase = phase
        self.min_fidelity = min_fidelity
        self.tolerance = tolerance

    def roles(self) -> list[Role]:
        return ["hub", *_SENSORS]

    def _demand(self) -> Demand:
        return Demand(min_fidelity=self.min_fidelity, purpose="keep")

    def run(self, host: Host, role: Role, cfg: dict[str, object]) -> AppOutcome:
        rounds = cfg_int(cfg, "rounds", self.rounds)
        if rounds < 0:
            raise ValueError(f"rounds must be >= 0, got {rounds}")
        theta = cfg_float(cfg, "phase", self.phase)
        if not math.isfinite(theta) or not (0.0 <= theta <= _MAX_PHASE):
            raise ValueError(f"phase must be finite in [0, pi/4], got {theta!r}")
        if role == "hub":
            return self._hub(host, rounds, theta)
        return self._sensor(host, role, rounds, theta)

    def _hub(self, host: Host, rounds: int, theta: float) -> AppOutcome:
        eprs = [host.epr_socket(s) for s in _SENSORS]
        clss = [host.classical_socket(s) for s in _SENSORS]
        even = 0
        for _ in range(rounds):
            shares = []
            for epr in eprs:
                q = epr.request(1, self._demand())[0].qubit
                assert q is not None
                shares.append(q)
            root, others = shares[0], shares[1:]
            # Fuse three Bell pairs into a 4-party GHZ across (sensor1, hub, sensor2, sensor3).
            for other in others:
                root.cnot(other)
            corrections = [0] + [q.measure(Basis.Z) for q in others]
            for cls, corr in zip(clss, corrections, strict=True):
                cls.send(bytes([corr]))
            # Apply local magnetic-field phase and measure in X.
            root.apply(Gate.RZ, theta)
            hub_bit = root.measure(Basis.X)
            host.record_measurement(Basis.X, hub_bit)
            parity = hub_bit
            for cls in clss:
                parity ^= cls.recv()[0]
            if parity == 0:
                even += 1

        for cls in clss:
            cls.send(bytes([even >> 8, even & 0xFF]))
        return self._outcome("hub", even, rounds, theta)

    def _sensor(self, host: Host, role: Role, rounds: int, theta: float) -> AppOutcome:
        epr = host.epr_socket("hub")
        cls = host.classical_socket("hub")
        for _ in range(rounds):
            share = epr.request(1, self._demand())[0].qubit
            assert share is not None
            if cls.recv()[0]:
                share.apply(Gate.X)
            share.apply(Gate.RZ, theta)
            bit = share.measure(Basis.X)
            host.record_measurement(Basis.X, bit)
            cls.send(bytes([bit]))
        tally = cls.recv()
        even = (tally[0] << 8) | tally[1]
        return self._outcome(role, even, rounds, theta)

    def _outcome(self, role: Role, even: int, rounds: int, theta: float) -> AppOutcome:
        if rounds == 0:
            return AppOutcome(
                role=role,
                success=False,
                utility=0.0,
                payload={"theta": theta, "theta_hat": 0.0, "error": theta, "even": 0, "rounds": 0},
            )
        correlation = 2.0 * (even / rounds) - 1.0  # <X^4> ~= cos(4 * theta)
        theta_hat = math.acos(max(-1.0, min(1.0, correlation))) / _N_PARTIES
        error = abs(theta_hat - theta)
        utility = max(0.0, 1.0 - error / _MAX_PHASE)
        return AppOutcome(
            role=role,
            success=error < self.tolerance,
            utility=utility,
            payload={
                "theta": theta,
                "theta_hat": theta_hat,
                "error": error,
                "even": even,
                "rounds": rounds,
            },
        )
