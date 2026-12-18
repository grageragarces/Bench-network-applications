"""Clifford / stabilizer backend: `ReferenceBackend` backed by Stim."""

from __future__ import annotations

import numpy as np

from qnetbench.backends.reference.backend import ReferenceBackend
from qnetbench.backends.reference.qstate import StateRegister
from qnetbench.backends.stabilizer.register import StabilizerRegister

BACKEND_NAME = "stabilizer"


class StabilizerBackend(ReferenceBackend):
    """Drop-in Clifford backend sharing the reference engine and link model.

    Replaces the O(2^n) statevector register with `StabilizerRegister` (Stim)
    so Clifford applications scale to hundreds of qubits while preserving the
    reference backend's timing, link noise, staleness, and memory-decay models.
    """

    backend_name: str = BACKEND_NAME

    def _make_register(self, rng: np.random.Generator) -> StateRegister:
        return StabilizerRegister(rng)
