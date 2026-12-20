"""Entanglement-assisted long-baseline interferometry (`quantum_vlbi`).

Models two distant optical telescopes (`alice` and `bob`) observing a faint
astronomical point source (Gottesman-Jennewein-Croke interferometry). Sky photons
arrive as a sparse Poisson process at mean rate `photon_rate_hz`; whenever a photon
arrives at time `t_k`, both telescopes require a fresh shared EPR pair within a hard
`simultaneity_window` (both `deadline = t_k + simultaneity_window` and
`staleness_tolerance = simultaneity_window`) to interfere the nonlocal modes before
the photon decoheres.

On each captured pair, the astronomical baseline imparts phase `phi` (`RZ(phi)` at
`bob`), and alternating X/X and X/Y quadrature measurements extract the complex
interferometric visibility:

    V * exp(i * phi) = <X_A X_B> + i * <X_A Y_B>

Utility combines the on-time photon capture fraction, measured fringe visibility
amplitude V, and baseline phase accuracy, so the workload is simultaneously
sensitive to link latency/deadlines (missed simultaneity windows), link fidelity,
and memory dephasing.
"""

from __future__ import annotations

import math
import random

from qnetbench.api import AppOutcome, Basis, Demand, Gate, Host, Role
from qnetbench.apps.util import cfg_float, cfg_int

_PEER = {"alice": "bob", "bob": "alice"}


def _wrap_angle_diff(a: float, b: float) -> float:
    """Shortest unsigned angular distance on the circle in [0, pi]."""
    diff = (a - b + math.pi) % (2.0 * math.pi) - math.pi
    return abs(diff)


class QuantumVLBI:
    """Poisson-triggered entanglement-assisted VLBI interferometry benchmark."""

    name = "quantum_vlbi"

    def __init__(
        self,
        photons: int = 128,
        photon_rate_hz: float = 200.0,
        simultaneity_window: float = 5e-3,
        phase: float = math.pi / 3.0,
        min_fidelity: float = 0.9,
        sky_seed: int = 0,
    ) -> None:
        self.photons = photons
        self.photon_rate_hz = photon_rate_hz
        self.simultaneity_window = simultaneity_window
        self.phase = phase
        self.min_fidelity = min_fidelity
        self.sky_seed = sky_seed

    def roles(self) -> list[Role]:
        return ["alice", "bob"]

    def run(self, host: Host, role: Role, cfg: dict[str, object]) -> AppOutcome:
        photons = cfg_int(cfg, "photons", self.photons)
        if photons < 0:
            raise ValueError(f"photons must be >= 0, got {photons}")
        photon_rate_hz = cfg_float(cfg, "photon_rate_hz", self.photon_rate_hz)
        if not math.isfinite(photon_rate_hz) or photon_rate_hz <= 0.0:
            raise ValueError(f"photon_rate_hz must be finite and > 0, got {photon_rate_hz!r}")
        window = cfg_float(cfg, "simultaneity_window", self.simultaneity_window)
        if not math.isfinite(window) or window <= 0.0:
            raise ValueError(f"simultaneity_window must be finite and > 0, got {window!r}")
        phi = cfg_float(cfg, "phase", self.phase)
        if not math.isfinite(phi):
            raise ValueError(f"phase must be finite, got {phi!r}")
        sky_seed = cfg_int(cfg, "sky_seed", self.sky_seed)

        peer = _PEER[role]
        epr = host.epr_socket(peer)
        cls = host.classical_socket(peer)

        # Shared astronomical photon arrival times (external physical sky signal).
        sky_rng = random.Random(sky_seed)
        arrivals: list[float] = []
        t_sky = 0.0
        for _ in range(photons):
            t_sky += sky_rng.expovariate(photon_rate_hz)
            arrivals.append(t_sky)

        local_bits: list[int] = []
        captured: list[int] = []  # 1 if pair arrived within the photon's simultaneity window

        for idx, t_photon in enumerate(arrivals):
            if host.now() < t_photon:
                host.sleep(t_photon - host.now())
            deadline = t_photon + window
            demand = Demand(
                min_fidelity=self.min_fidelity,
                deadline=deadline,
                staleness_tolerance=window,
                purpose="keep",
            )
            handle = epr.request(1, demand)[0]
            assert handle.qubit is not None
            on_time = host.now() <= deadline + 1e-12

            # Even photons probe <X_A X_B> = cos(phi); odd photons probe <X_A Y_B> = sin(phi).
            if role == "bob":
                handle.qubit.apply(Gate.RZ, phi)
                basis = Basis.X if idx % 2 == 0 else Basis.Y
            else:
                basis = Basis.X
            bit = handle.qubit.measure(basis)
            host.record_measurement(basis, bit)
            local_bits.append(bit)
            captured.append(1 if on_time else 0)

        if photons == 0:
            return AppOutcome(
                role=role,
                success=False,
                utility=0.0,
                payload={
                    "phi": phi,
                    "phi_hat": 0.0,
                    "visibility": 0.0,
                    "capture_rate": 0.0,
                    "captured": 0,
                    "photons": 0,
                },
            )

        cls.send(bytes(local_bits))
        their_bits = list(cls.recv())

        xx_sum = 0.0
        xx_n = 0
        xy_sum = 0.0
        xy_n = 0
        for idx in range(photons):
            if not captured[idx]:
                continue
            corr = 1.0 if local_bits[idx] == their_bits[idx] else -1.0
            if idx % 2 == 0:
                xx_sum += corr
                xx_n += 1
            else:
                xy_sum += corr
                xy_n += 1

        n_captured = xx_n + xy_n
        capture_rate = n_captured / photons
        if xx_n == 0 or xy_n == 0:
            return AppOutcome(
                role=role,
                success=False,
                utility=0.0,
                payload={
                    "phi": phi,
                    "phi_hat": 0.0,
                    "visibility": 0.0,
                    "capture_rate": capture_rate,
                    "captured": n_captured,
                    "photons": photons,
                },
            )

        re_v = xx_sum / xx_n
        im_v = xy_sum / xy_n
        visibility = min(1.0, math.hypot(re_v, im_v))
        phi_hat = math.atan2(im_v, re_v)
        phase_error = _wrap_angle_diff(phi_hat, phi)
        phase_score = max(0.0, 1.0 - phase_error / math.pi)
        utility = max(0.0, min(1.0, capture_rate * visibility * phase_score))
        return AppOutcome(
            role=role,
            success=capture_rate >= 0.5 and visibility >= 0.5 and phase_error < 0.35,
            utility=utility,
            payload={
                "phi": phi,
                "phi_hat": phi_hat,
                "phase_error": phase_error,
                "visibility": visibility,
                "capture_rate": capture_rate,
                "captured": n_captured,
                "photons": photons,
            },
        )
