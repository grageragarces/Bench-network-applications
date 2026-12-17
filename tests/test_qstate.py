"""Unit tests for the reference statevector simulator — the physics the whole
suite's correctness rests on."""

from __future__ import annotations

import numpy as np
import pytest

from qnetbench.backends.reference.qstate import Register, gate_matrix


def _reg(seed: int = 0) -> Register:
    return Register(np.random.default_rng(seed))


def test_x_flips_and_measurement_is_destructive() -> None:
    reg = _reg()
    q = reg.alloc()
    reg.apply_1q(q, gate_matrix("X", ()))
    assert reg.n == 1
    assert reg.measure(q, "Z") == 1
    assert reg.n == 0  # measurement frees the qubit


def test_bell_pair_is_perfectly_correlated_in_z_and_x() -> None:
    for basis in ("Z", "X"):
        agree = 0
        for s in range(200):
            reg = _reg(s)
            a, b = reg.make_bell_pair(1.0)
            if reg.measure(a, basis) == reg.measure(b, basis):
                agree += 1
        assert agree == 200, basis


def test_werner_noise_lowers_correlation() -> None:
    fidelity = 0.8
    disagree = 0
    trials = 2000
    for s in range(trials):
        reg = _reg(s)
        a, b = reg.make_bell_pair(fidelity)
        if reg.measure(a, "Z") != reg.measure(b, "Z"):
            disagree += 1
    # Werner state: P(error | matched basis) = 2(1-F)/3.
    expected = 2 * (1 - fidelity) / 3
    assert abs(disagree / trials - expected) < 0.03


def test_chsh_reaches_tsirelson_bound() -> None:
    def measure_obs(reg: Register, qid: int, angle: float) -> int:
        reg.apply_1q(qid, gate_matrix("RY", (-angle,)))
        return 1 - 2 * reg.measure(qid, "Z")  # +1 / -1

    settings = {
        ("a0", "b0"): (0.0, np.pi / 4),
        ("a0", "b1"): (0.0, -np.pi / 4),
        ("a1", "b0"): (np.pi / 2, np.pi / 4),
        ("a1", "b1"): (np.pi / 2, -np.pi / 4),
    }
    corr = {}
    trials = 4000
    for offset, (key, (pa, pb)) in enumerate(settings.items()):
        total = 0
        for s in range(trials):
            reg = _reg(offset * 100_000 + s)  # deterministic, disjoint seed ranges
            a, b = reg.make_bell_pair(1.0)
            total += measure_obs(reg, a, pa) * measure_obs(reg, b, pb)
        corr[key] = total / trials
    s_value = corr[("a0", "b0")] + corr[("a0", "b1")] + corr[("a1", "b0")] - corr[("a1", "b1")]
    assert abs(s_value) > 2.6  # violates the classical bound of 2, near 2√2 ≈ 2.83


@pytest.mark.parametrize("c_idx,t_idx", [(0, 2), (2, 0), (1, 3), (3, 1)])
def test_cnot_and_cz_match_basis_definitions(c_idx: int, t_idx: int) -> None:
    # Check both control < target and control > target on a 4-qubit register.
    rng = np.random.default_rng(123)
    raw = rng.normal(size=16) + 1j * rng.normal(size=16)
    psi0 = raw / np.linalg.norm(raw)

    reg_cnot = _reg()
    qs_cnot = [reg_cnot.alloc() for _ in range(4)]
    reg_cnot._state = psi0.copy()
    reg_cnot.cnot(qs_cnot[c_idx], qs_cnot[t_idx])

    expected_cnot = np.zeros_like(psi0)
    for i in range(16):
        c_bit = (i >> (3 - c_idx)) & 1
        j = i ^ (1 << (3 - t_idx)) if c_bit else i
        expected_cnot[j] = psi0[i]
    np.testing.assert_allclose(reg_cnot._state, expected_cnot)

    reg_cz = _reg()
    qs_cz = [reg_cz.alloc() for _ in range(4)]
    reg_cz._state = psi0.copy()
    reg_cz.cz(qs_cz[c_idx], qs_cz[t_idx])

    expected_cz = psi0.copy()
    for i in range(16):
        if ((i >> (3 - c_idx)) & 1) and ((i >> (3 - t_idx)) & 1):
            expected_cz[i] = -expected_cz[i]
    np.testing.assert_allclose(reg_cz._state, expected_cz)


def test_two_qubit_gates_reject_identical_qubits() -> None:
    reg = _reg()
    q = reg.alloc()
    with pytest.raises(ValueError, match="distinct"):
        reg.cnot(q, q)
    with pytest.raises(ValueError, match="distinct"):
        reg.cz(q, q)


def test_measure_middle_qubit_collapses_ghz_state() -> None:
    for seed in range(20):
        reg = _reg(seed)
        q0, q1, q2 = reg.alloc(), reg.alloc(), reg.alloc()
        reg.apply_1q(q0, gate_matrix("H", ()))
        reg.cnot(q0, q1)
        reg.cnot(q1, q2)
        m1 = reg.measure(q1, "Z")
        assert reg.n == 2
        assert reg.measure(q0, "Z") == m1
        assert reg.measure(q2, "Z") == m1
        assert reg.n == 0
