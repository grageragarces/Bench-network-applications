"""Optional Clifford / stabilizer backend powered by Stim (`qnetbench[stim]`)."""

from qnetbench.backends.stabilizer.backend import BACKEND_NAME, StabilizerBackend
from qnetbench.backends.stabilizer.register import StabilizerRegister

__all__ = ["BACKEND_NAME", "StabilizerBackend", "StabilizerRegister"]
