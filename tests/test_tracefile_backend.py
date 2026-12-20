"""Tests for the dependency-free `TraceFileBackend` and `load_supply`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from qnetbench.backends.reference.engine import ApplicationFailure
from qnetbench.backends.tracefile import BACKEND_NAME, TraceFileBackend, load_supply
from qnetbench.harness.cli import main as cli_main
from qnetbench.harness.runner import run_once
from qnetbench.metrics import compute_report
from qnetbench.tenancy import ExecutionModel, TenantSpec, application_utility, run_tenants
from qnetbench.topology import LinkModel, line2, star
from qnetbench.trace.io import write_trace

_EXAMPLE_FIXTURE = (
    Path(__file__).resolve().parents[1] / "docs" / "examples" / "nv_link_supply.jsonl"
)


def test_jsonl_dt_and_timestamp_streams_reproduce_identical_runs(tmp_path: Path) -> None:
    dts = [0.002, 0.003, 0.001, 0.004] * 20
    fids = [1.0] * len(dts)

    dt_path = tmp_path / "by_dt.jsonl"
    dt_path.write_text(
        "\n".join(json.dumps({"dt": dt, "fidelity": f}) for dt, f in zip(dts, fids, strict=True))
        + "\n",
        encoding="utf-8",
    )

    t_acc = 0.0
    t_lines = []
    for dt, f in zip(dts, fids, strict=True):
        t_acc += dt
        t_lines.append(json.dumps({"t": t_acc, "fidelity": f}))
    t_path = tmp_path / "by_t.jsonl"
    t_path.write_text("\n".join(t_lines) + "\n", encoding="utf-8")

    ev_dt = run_once(
        "distributed_gate",
        seed=0,
        backend="tracefile",
        cfg={"reps": 16},
        supply_options={"trace_path": dt_path},
    )
    ev_t = run_once(
        "distributed_gate",
        seed=0,
        backend="tracefile",
        cfg={"reps": 16},
        supply_options={"trace_path": t_path},
    )
    rep_dt = compute_report(ev_dt)
    rep_t = compute_report(ev_t)
    assert rep_dt.backend == BACKEND_NAME
    assert rep_dt.app_success is True
    assert rep_dt.app_utility == 1.0
    assert rep_t.app_utility == 1.0
    assert rep_dt.latency_mean == pytest.approx(rep_t.latency_mean, rel=1e-12)
    assert ev_dt == run_once(
        "distributed_gate",
        seed=0,
        backend="tracefile",
        cfg={"reps": 16},
        supply_options={"trace_path": dt_path},
    )


def test_roundtrip_replay_from_generated_qnetbench_trace(tmp_path: Path) -> None:
    ref_events = run_once(
        "qkd",
        seed=4,
        topology=line2(link=LinkModel(1e-3, 0.99, 0.0)),
    )
    trace_path = tmp_path / "qkd_ref.jsonl"
    write_trace(trace_path, ref_events)

    replay_events = run_once(
        "qkd",
        seed=4,
        backend="tracefile",
        supply_options={"trace_path": trace_path},
    )
    ref_rep = compute_report(ref_events)
    replay_rep = compute_report(replay_events)
    assert replay_rep.backend == BACKEND_NAME
    assert replay_rep.n_delivered == ref_rep.n_delivered
    assert replay_rep.mean_fidelity == pytest.approx(ref_rep.mean_fidelity, abs=1e-12)
    assert replay_rep.app_utility == pytest.approx(ref_rep.app_utility, abs=1e-12)


def test_csv_with_bell_weights_preserves_dephasing_noise_shape(tmp_path: Path) -> None:
    # Pure dephasing (80% Φ+, 20% Φ-): Z-basis distributed_gate stays 1.0, X-basis degrades!
    rows = ["dt,fidelity,w_phi_plus,w_psi_plus,w_phi_minus,w_psi_minus"]
    for _ in range(64):
        rows.append("0.001,0.8,0.8,0.0,0.2,0.0")
    csv_path = tmp_path / "dephased.csv"
    csv_path.write_text("\n".join(rows) + "\n", encoding="utf-8")

    rep_z = compute_report(
        run_once(
            "distributed_gate",
            seed=0,
            backend="tracefile",
            cfg={"reps": 32, "basis": "z"},
            supply_options={"trace_path": csv_path},
        )
    )
    rep_x = compute_report(
        run_once(
            "distributed_gate",
            seed=0,
            backend="tracefile",
            cfg={"reps": 32, "basis": "x"},
            supply_options={"trace_path": csv_path},
        )
    )
    assert rep_z.app_utility == 1.0
    assert rep_x.app_utility < 1.0


def test_per_edge_trace_file_routes_records_to_multipartite_edges(tmp_path: Path) -> None:
    # 3-party entanglement_swap star: repeater-alice (F=1.0), repeater-bob (F=0.5)
    lines = []
    for _ in range(40):
        lines.append(json.dumps({"src": "repeater", "dst": "alice", "dt": 0.001, "fidelity": 1.0}))
        lines.append(json.dumps({"edge": ["repeater", "bob"], "dt": 0.002, "fidelity": 0.5}))
    path = tmp_path / "per_edge.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    topo = star("repeater", ["alice", "bob"])
    events = TraceFileBackend(topo, seed=0, trace_path=path).run(
        __import__("qnetbench.apps", fromlist=["get_app"]).get_app("entanglement_swap"),
        {"rounds": 16},
        {"repeater": "repeater", "alice": "alice", "bob": "bob"},
    )
    rep = compute_report(events)
    assert rep.backend == BACKEND_NAME
    assert rep.mean_fidelity == pytest.approx(0.75, abs=1e-9)


def test_exhaustion_raises_unless_loop_is_enabled(tmp_path: Path) -> None:
    short = tmp_path / "short.jsonl"
    short.write_text('{"dt": 0.001, "fidelity": 1.0}\n' * 4, encoding="utf-8")

    with pytest.raises(ApplicationFailure) as exc_info:
        run_once(
            "distributed_gate",
            seed=0,
            backend="tracefile",
            cfg={"reps": 10},
            supply_options={"trace_path": short},
        )
    assert isinstance(exc_info.value.__cause__, RuntimeError)
    assert "exhausted" in str(exc_info.value.__cause__)

    looped = compute_report(
        run_once(
            "distributed_gate",
            seed=0,
            backend="tracefile",
            cfg={"reps": 10},
            supply_options={"trace_path": short, "loop": True},
        )
    )
    assert looped.app_utility == 1.0
    assert looped.n_delivered == 10


def test_tenancy_and_cli_work_with_example_fixture(capsys: pytest.CaptureFixture[str]) -> None:
    assert _EXAMPLE_FIXTURE.is_file()
    res = run_tenants(
        [
            TenantSpec("g", "distributed_gate", {"reps": 8}),
            TenantSpec("q", "qkd", {"rounds": 16}),
        ],
        seed=0,
        supply="tracefile",
        supply_options={"trace_path": _EXAMPLE_FIXTURE, "loop": True},
        model=ExecutionModel(arrivals="closed_loop", aging="none"),
    )
    assert application_utility(res.traces["g"]) > 0.7

    rc = cli_main(
        [
            "run",
            "distributed_gate",
            "--backend",
            "tracefile",
            "--trace-file",
            str(_EXAMPLE_FIXTURE),
            "--trace-loop",
            "--json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["backend"] == "tracefile"
    assert payload["app_utility"] > 0.7


def test_load_supply_and_backend_validation_errors(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_supply(tmp_path / "missing.jsonl")

    empty = tmp_path / "empty.jsonl"
    empty.write_text("\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no delivery records"):
        load_supply(empty)

    non_mono = tmp_path / "non_mono.jsonl"
    non_mono.write_text(
        '{"t": 0.005, "fidelity": 0.95}\n{"t": 0.002, "fidelity": 0.95}\n', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="non-decreasing"):
        load_supply(non_mono)

    bad_fid = tmp_path / "bad_fid.csv"
    bad_fid.write_text("dt,fidelity\n0.001,1.2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="fidelity"):
        load_supply(bad_fid)

    bad_dt = tmp_path / "bad_dt.jsonl"
    bad_dt.write_text('{"dt": -0.001, "fidelity": 0.9}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="dt must be >= 0"):
        load_supply(bad_dt)

    mixed = tmp_path / "mixed.jsonl"
    mixed.write_text(
        '{"dt": 0.001, "fidelity": 0.9}\n{"t": 0.002, "fidelity": 0.9}\n', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="cannot mix 'dt' and 't'"):
        load_supply(mixed)

    bad_w = tmp_path / "bad_w.jsonl"
    bad_w.write_text('{"dt": 0.001, "fidelity": 0.9, "weights": [0, 0, 0, 0]}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="Bell weights"):
        load_supply(bad_w)

    with pytest.raises(ValueError, match="trace_path"):
        run_once("qkd", backend="tracefile")
