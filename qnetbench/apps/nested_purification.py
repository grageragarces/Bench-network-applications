"""Adaptive multi-round entanglement purification (`nested_purification`).

Unlike single-round fixed `distillation`, `nested_purification` executes recursive
$k$-level DEJMPS recurrence with adaptive retry-on-failure up to a per-unit attempt
cap. Producing one level-$k$ purified pair requires two surviving level-$(k-1)$
pairs; the first surviving pair stays held in quantum memory while its sibling
subtree is generated and purified, and any failed heralding check discards that
subtree and retries adaptively.

Demand signature: state-dependent adaptive burstiness (raw pair count per output
unit grows as link fidelity drops and intermediate heralding fails), low raw
`min_fidelity` bar, tight `staleness_tolerance`, and strong held-qubit memory
pressure on surviving intermediate pairs. Pure Clifford — runs on `reference`,
`stabilizer`, and `sequence`.

Utility is the estimated singlet fraction (fidelity to $|\\Phi^+\\rangle$) of the
produced level-$k$ pairs scaled by the unit completion rate, or `0.0` if no
level-$k$ pairs complete.
"""

from __future__ import annotations

from qnetbench.api import AppOutcome, Basis, ClassicalSocket, Demand, EPRSocket, Host, Qubit, Role
from qnetbench.apps.purify import (
    correlation_test,
    distill_step,
    singlet_fraction,
    test_basis,
)
from qnetbench.apps.util import cfg_int

_SIGN = {"alice": 1, "bob": -1}
_PEER = {"alice": "bob", "bob": "alice"}


class NestedPurification:
    """Adaptive $k$-level nested DEJMPS entanglement purification benchmark."""

    name = "nested_purification"

    def __init__(
        self,
        levels: int = 2,
        target_units: int = 24,
        max_raw_per_unit: int = 32,
        control_rounds: int = 24,
        min_fidelity: float = 0.5,
        staleness_tolerance: float = 2e-3,
    ) -> None:
        self.levels = levels
        self.target_units = target_units
        self.max_raw_per_unit = max_raw_per_unit
        self.control_rounds = control_rounds
        self.min_fidelity = min_fidelity
        self.staleness_tolerance = staleness_tolerance

    def roles(self) -> list[Role]:
        return ["alice", "bob"]

    def _demand(self) -> Demand:
        return Demand(
            min_fidelity=self.min_fidelity,
            staleness_tolerance=self.staleness_tolerance,
            purpose="keep",
        )

    def _produce_level(
        self,
        level: int,
        epr: EPRSocket,
        cls: ClassicalSocket,
        sign: int,
        budget: list[int],
    ) -> Qubit | None:
        """Recursively build one level-`level` DEJMPS pair within `budget[0]` raw pairs."""
        if level == 0:
            if budget[0] <= 0:
                return None
            budget[0] -= 1
            handle = epr.request(1, self._demand())[0]
            assert handle.qubit is not None
            return handle.qubit

        min_needed = 1 << level
        while budget[0] >= min_needed:
            left = self._produce_level(level - 1, epr, cls, sign, budget)
            if left is None:
                return None
            right = self._produce_level(level - 1, epr, cls, sign, budget)
            if right is None:
                left.free()
                return None
            if distill_step(left, right, cls, sign=sign):
                return left
            left.free()
        return None

    def run(self, host: Host, role: Role, cfg: dict[str, object]) -> AppOutcome:
        levels = cfg_int(cfg, "levels", self.levels)
        if levels < 1 or levels > 4:
            raise ValueError(f"levels must be in [1, 4], got {levels}")
        target_units = cfg_int(cfg, "target_units", self.target_units)
        if target_units < 0:
            raise ValueError(f"target_units must be >= 0, got {target_units}")
        max_raw_per_unit = cfg_int(cfg, "max_raw_per_unit", self.max_raw_per_unit)
        if max_raw_per_unit < (1 << levels):
            raise ValueError(
                f"max_raw_per_unit must be >= 2**levels ({1 << levels}), got {max_raw_per_unit}"
            )
        control = cfg_int(cfg, "control_rounds", self.control_rounds)
        if control < 0:
            raise ValueError(f"control_rounds must be >= 0, got {control}")

        peer = _PEER[role]
        sign = _SIGN[role]
        epr = host.epr_socket(peer)
        cls = host.classical_socket(peer)

        # Control sample of raw input pairs (3-basis tomography for singlet fraction).
        raw_tally: dict[Basis, tuple[int, int]] = {}
        for i in range(control):
            handle = epr.request(1, self._demand())[0]
            assert handle.qubit is not None
            basis = test_basis(i)
            ok, n = raw_tally.get(basis, (0, 0))
            raw_tally[basis] = (ok + int(correlation_test(handle.qubit, cls, basis)), n + 1)

        # Adaptive nested purification: produce up to `target_units` level-`levels` pairs.
        produced = 0
        raw_consumed = 0
        purified_tally: dict[Basis, tuple[int, int]] = {}
        for i in range(target_units):
            budget = [max_raw_per_unit]
            qubit = self._produce_level(levels, epr, cls, sign, budget)
            raw_consumed += max_raw_per_unit - budget[0]
            if qubit is not None:
                produced += 1
                basis = test_basis(i)
                ok, n = purified_tally.get(basis, (0, 0))
                purified_tally[basis] = (ok + int(correlation_test(qubit, cls, basis)), n + 1)

        raw_quality = singlet_fraction(raw_tally) if control else 0.0
        purified_quality = singlet_fraction(purified_tally)
        completion = produced / target_units if target_units else 0.0
        pair_yield = produced / raw_consumed if raw_consumed else 0.0
        utility = purified_quality * completion
        success = (
            produced > 0
            and purified_quality > 0.5
            and (control == 0 or purified_quality >= raw_quality)
        )
        return AppOutcome(
            role=role,
            success=success,
            utility=utility,
            payload={
                "levels": levels,
                "produced": produced,
                "target_units": target_units,
                "raw_consumed": raw_consumed,
                "raw_quality": raw_quality,
                "purified_quality": purified_quality,
                "pair_yield": pair_yield,
            },
        )
