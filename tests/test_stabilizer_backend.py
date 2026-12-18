"""Optional Stim Clifford / stabilizer backend tests.

Skipped unless the optional `stim` extra is installed (`pip install qnetbench[stim]`).
"""

from __future__ import annotations

import importlib.util
import math
import time

import numpy as np
import pytest

from qnetbench.apps import get_app
from qnetbench.apps.dqc import DQC
from qnetbench.backends.reference.engine import ApplicationFailure
from qnetbench.backends.reference.qstate import Register, gate_matrix
from qnetbench.circuits import ghz, graph_state
from qnetbench.harness.runner import run_once
from qnetbench.metrics import compute_report
from qnetbench.topology import LinkModel, default_topology, line2

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("stim") is None,
    reason="requires the optional 'stim' extra (pip install qnetbench[stim])",
)

BACKEND = "stabilizer"
_PERFECT_LINK = LinkModel(attempt_latency=1e-3, link_fidelity=1.0, fidelity_std=0.0)

# Clifford applications across core + contributed + Clifford DQC families.
_CLIFFORD_APPS: tuple[str, ...] = (
    "qkd",
    "bb84",
    "b92",
    "six_state",
    "distributed_gate",
    "distillation",
    "distilled_gate",
    "distributed_syndrome",
    "entanglement_swap",
    "multihop_qkd",
    "shared_randomness",
    "oblivious_transfer",
    "position_verification",
    "secret_sharing",
    "threshold_secret_sharing",
    "conference_key",
    "leader_election",
    "anonymous_transmission",
    "byzantine_agreement",
    "star_switch_routing",
    "mdi_qkd",
    "quantum_money",
    "quantum_digital_signatures",
    "dqc_ghz4",
    "dqc_ghz10",
    "dqc_graph4",
    "dqc_graph10",
)

# Apps that intentionally execute non-Clifford gates (T or fractional rotations like k*pi/4).
_NON_CLIFFORD_APPS: tuple[str, ...] = (
    "chsh",
    "clock_sync",
    "bqc",
    "dqc_qft4",
    "teleportation",
    "heralded_teleport",
)


def _perfect_topo(app_name: str):
    return default_topology(get_app(app_name).roles(), link=_PERFECT_LINK)


@pytest.mark.parametrize("app_name", _CLIFFORD_APPS)
def test_clifford_apps_match_reference_invariants_at_perfect_fidelity(app_name: str) -> None:
    topo = _perfect_topo(app_name)
    ref_rep = compute_report(run_once(app_name, seed=0, backend="reference", topology=topo))
    stab_rep = compute_report(run_once(app_name, seed=0, backend=BACKEND, topology=topo))

    assert stab_rep.backend == BACKEND
    assert stab_rep.app_success is True
    assert stab_rep.n_delivered == ref_rep.n_delivered
    assert stab_rep.classical_msgs == ref_rep.classical_msgs
    if ref_rep.app_utility == 1.0:
        assert stab_rep.app_utility == 1.0
    else:
        # Protocols with random sifting (e.g. b92, mdi_qkd) match statistically.
        assert stab_rep.app_utility > 0.0
        assert abs(stab_rep.app_utility - ref_rep.app_utility) < 0.2


@pytest.mark.parametrize("app_name", _NON_CLIFFORD_APPS)
def test_non_clifford_apps_raise_clear_error(app_name: str) -> None:
    with pytest.raises(ApplicationFailure) as exc_info:
        run_once(app_name, seed=0, backend=BACKEND)
    assert isinstance(exc_info.value.__cause__, ValueError)
    assert "Clifford" in str(exc_info.value.__cause__)


def test_stabilizer_is_deterministic_in_seed() -> None:
    a = run_once("distributed_syndrome", seed=7, backend=BACKEND)
    b = run_once("distributed_syndrome", seed=7, backend=BACKEND)
    assert a == b


def test_stabilizer_supports_link_noise_staleness_and_contract_override() -> None:
    # Contract override
    events = run_once("qkd", seed=0, backend=BACKEND, demand_override={"min_fidelity": 0.5})
    assert {e.demand.min_fidelity for e in events if e.kind == "ent_requested"} == {0.5}

    # Link noise shapes & staleness (QKD measures in both Z and X, so all three noise shapes hit it)
    for noise in ("depolarizing", "dephasing", "bit_flip"):
        link = LinkModel(attempt_latency=1e-3, link_fidelity=0.75, fidelity_std=0.0, noise=noise)
        topo = line2(link=link)
        rep = compute_report(run_once("qkd", seed=1, backend=BACKEND, topology=topo))
        assert rep.app_utility < 0.25

    fresh = compute_report(
        run_once(
            "distributed_gate",
            seed=2,
            backend=BACKEND,
            topology=line2(link=_PERFECT_LINK),
            pair_age=0.0,
            coherence_time=0.01,
        )
    )
    stale = compute_report(
        run_once(
            "distributed_gate",
            seed=2,
            backend=BACKEND,
            topology=line2(link=_PERFECT_LINK),
            pair_age=0.05,
            coherence_time=0.01,
        )
    )
    assert fresh.app_utility == 1.0
    assert stale.app_utility < fresh.app_utility


def test_stabilizer_register_clifford_rotations_and_slot_recycling() -> None:
    from qnetbench.backends.stabilizer import StabilizerRegister

    # Verify RX/RY/RZ at multiples of pi/2 match statevector expectation values.
    for rot in ("RX", "RY", "RZ"):
        for k in range(-3, 5):
            angle = k * (math.pi / 2.0)
            for basis in ("X", "Y", "Z"):
                # Statevector probability of measuring 1 on H|0> -> rot(angle) -> measure(basis)
                sv_reg = Register(np.random.default_rng(0))
                q = sv_reg.alloc()
                sv_reg.apply_gate(q, "H")
                sv_reg.apply_gate(q, "S")
                sv_reg.apply_gate(q, rot, (angle,))
                if basis == "X":
                    sv_reg.apply_gate(q, "H")
                elif basis == "Y":
                    sv_reg.apply_gate(q, "RZ", (-math.pi / 2.0,))
                    sv_reg.apply_gate(q, "H")
                p1_sv = float(abs(sv_reg._state[1]) ** 2)

                # Deterministic eigenvalues (0 or 1) must match exactly on Stim.
                if math.isclose(p1_sv, 0.0, abs_tol=1e-9) or math.isclose(
                    p1_sv, 1.0, abs_tol=1e-9
                ):
                    st_reg = StabilizerRegister(np.random.default_rng(0))
                    sq = st_reg.alloc()
                    st_reg.apply_gate(sq, "H")
                    st_reg.apply_gate(sq, "S")
                    st_reg.apply_gate(sq, rot, (angle,))
                    outcome = st_reg.measure(sq, basis)
                    assert outcome == round(p1_sv), f"{rot}({angle}) basis={basis}"

    # Non-Clifford angle and T gate fail clearly.
    st_reg = StabilizerRegister(np.random.default_rng(0))
    sq = st_reg.alloc()
    with pytest.raises(ValueError, match="Clifford"):
        st_reg.apply_gate(sq, "T")
    with pytest.raises(ValueError, match="Clifford"):
        st_reg.apply_gate(sq, "RZ", (0.3,))
    with pytest.raises(ValueError, match="non-finite"):
        st_reg.apply_gate(sq, "RX", (math.nan,))
    st_reg.free(sq)

    # Slot recycling keeps Stim tableau width bounded across 200 sequential Bell pairs.
    for _ in range(200):
        a, b = st_reg.make_bell_pair(1.0)
        assert st_reg.measure(a, "Z") == st_reg.measure(b, "Z")
    assert st_reg.n == 0
    assert st_reg._next_slot <= 2

    # Verify Register.apply_gate matches Register.apply_1q
    r1 = Register(np.random.default_rng(0))
    r2 = Register(np.random.default_rng(0))
    q1, q2 = r1.alloc(), r2.alloc()
    r1.apply_gate(q1, "RY", (0.7,))
    r2.apply_1q(q2, gate_matrix("RY", (0.7,)))
    assert np.allclose(r1._state, r2._state)


@pytest.mark.parametrize("builder", [ghz, graph_state], ids=["dqc_ghz64", "dqc_graph64"])
def test_large_scale_64_qubit_clifford_dqc_runs_in_milliseconds(builder) -> None:
    from qnetbench.backends.stabilizer import StabilizerBackend

    app = DQC(builder(64))
    topo = line2(link=_PERFECT_LINK)
    backend = StabilizerBackend(topo, seed=0)

    t0 = time.perf_counter()
    events = backend.run(app, {}, {"alice": "alice", "bob": "bob"})
    elapsed = time.perf_counter() - t0

    rep = compute_report(events)
    assert rep.backend == BACKEND
    assert rep.app_success is True
    assert rep.app_utility == 1.0
    assert rep.n_delivered > 0
    assert elapsed < 2.0, f"{app.name} took {elapsed:.3f}s (expected milliseconds)"
