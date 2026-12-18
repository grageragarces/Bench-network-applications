"""Tests for canonical scheduling scenarios, `qnetbench score`, and `--link-noise`."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

from qnetbench.harness.cli import main
from qnetbench.policies.base import PendingRequest
from qnetbench.policies.builtin import available_policies
from qnetbench.scenarios import (
    available_scenarios,
    get_scenario,
    load_policy,
    render_scores,
    score_policies,
    score_policy,
)


def test_canonical_scenarios_present() -> None:
    assert available_scenarios() == [
        "deadline_heavy",
        "fidelity_heavy",
        "verifiers",
        "gates",
        "switch",
    ]
    with pytest.raises(KeyError, match="unknown scenario"):
        get_scenario("does_not_exist")


def test_load_policy_resolves_names_and_import_specs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert load_policy("edf").name == "edf"
    assert load_policy("qnetbench.policies.builtin:Edf").name == "edf"

    mod_file = tmp_path / "custom_sched_mod.py"
    mod_file.write_text(
        "class ReverseFifo:\n"
        "    name = 'reverse_fifo'\n"
        "    def order(self, pending, now):\n"
        "        ranked = sorted(pending, key=lambda p: (-p.request_time, p.req_id))\n"
        "        return [p.req_id for p in ranked]\n"
        "\n"
        "INSTANCE = ReverseFifo()\n"
        "NOT_A_POLICY = 42\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    importlib.invalidate_caches()
    try:
        assert load_policy("custom_sched_mod:ReverseFifo").name == "reverse_fifo"
        assert load_policy("custom_sched_mod:INSTANCE").name == "reverse_fifo"
        with pytest.raises(TypeError, match="Policy"):
            load_policy("custom_sched_mod:NOT_A_POLICY")
        with pytest.raises(ValueError, match="invalid policy spec"):
            load_policy(":ReverseFifo")
    finally:
        sys.modules.pop("custom_sched_mod", None)


@pytest.mark.parametrize("scenario", available_scenarios())
def test_score_policy_runs_all_five_scenarios(scenario: str) -> None:
    row = score_policy("edf", scenario, seeds=1)
    assert row.scenario == scenario
    assert row.policy == "edf"
    assert row.seeds == 1
    assert 0.0 <= row.worst_tenant <= row.satisfaction <= 1.0
    assert 0.0 <= row.utility <= 1.0
    assert row.finish > 0.0


def test_score_policy_accepts_unregistered_policy_without_polluting_registry() -> None:
    class LocalPolicy:
        name = "ephemeral_local_policy"

        def order(self, pending: list[PendingRequest], now: float) -> list[int]:
            return [p.req_id for p in sorted(pending, key=lambda p: (p.request_time, p.req_id))]

    before = available_policies()
    row = score_policy(LocalPolicy(), "verifiers", seeds=1)
    after = available_policies()
    assert row.policy == "ephemeral_local_policy"
    assert after == before

    # Must match fifo identically on the same seed.
    fifo = score_policy("fifo", "verifiers", seeds=1)
    assert row.satisfaction == pytest.approx(fifo.satisfaction)
    assert row.utility == pytest.approx(fifo.utility)
    assert row.finish == pytest.approx(fifo.finish)


def test_cli_score_custom_policy_and_json_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    mod_file = tmp_path / "cli_sched_mod.py"
    mod_file.write_text(
        "class MyEdf:\n"
        "    name = 'my_edf'\n"
        "    def order(self, pending, now):\n"
        "        def key(p):\n"
        "            return (p.effective_deadline(), p.request_time, p.req_id)\n"
        "        return [p.req_id for p in sorted(pending, key=key)]\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    importlib.invalidate_caches()
    try:
        rc = main(
            [
                "score",
                "--policy",
                "cli_sched_mod:MyEdf",
                "--scenario",
                "verifiers",
                "--seeds",
                "1",
                "--json",
            ]
        )
        assert rc == 0
        rows = json.loads(capsys.readouterr().out)
        # Default includes 3 built-in baselines + custom policy.
        assert [r["policy"] for r in rows] == ["fifo", "fidelity_first", "edf", "my_edf"]
        assert rows[-1]["satisfaction"] == pytest.approx(rows[2]["satisfaction"])

        rc2 = main(
            [
                "score",
                "--policy",
                "cli_sched_mod:MyEdf",
                "--no-baselines",
                "--scenario",
                "verifiers",
                "--seeds",
                "1",
            ]
        )
        assert rc2 == 0
        out = capsys.readouterr().out
        assert "my_edf" in out
        assert "fifo" not in out
    finally:
        sys.modules.pop("cli_sched_mod", None)


def test_cli_score_rejects_bad_arguments(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["score", "--scenario", "no_such_scenario", "--seeds", "1"]) == 2
    assert "unknown scenario" in capsys.readouterr().err

    rc = main(["score", "--policy", "no_such_policy", "--scenario", "verifiers", "--seeds", "1"])
    assert rc == 2
    assert "unknown policy" in capsys.readouterr().err


def test_cli_list_includes_scenarios(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["list"]) == 0
    out = capsys.readouterr().out
    assert "scenarios:" in out
    assert "verifiers" in out
    assert "switch" in out


def test_cli_run_link_noise_flag(capsys: pytest.CaptureFixture[str]) -> None:
    # In Z-basis distributed_gate, pure dephasing on the link leaves Z-basis truth table intact,
    # while bit_flip degrades utility.
    rc_deph = main(
        [
            "run",
            "distributed_gate",
            "--seed",
            "0",
            "--link-fidelity",
            "0.5",
            "--fidelity-std",
            "0.0",
            "--link-noise",
            "dephasing",
            "--json",
        ]
    )
    assert rc_deph == 0
    deph_report = json.loads(capsys.readouterr().out)

    rc_flip = main(
        [
            "run",
            "distributed_gate",
            "--seed",
            "0",
            "--link-fidelity",
            "0.5",
            "--fidelity-std",
            "0.0",
            "--link-noise",
            "bit_flip",
            "--json",
        ]
    )
    assert rc_flip == 0
    flip_report = json.loads(capsys.readouterr().out)

    assert deph_report["app_utility"] == 1.0
    assert flip_report["app_utility"] < 1.0


def test_render_scores_formats_table() -> None:
    rows = score_policies(["fifo", "edf"], scenarios=["verifiers"], seeds=1)
    table = render_scores(rows)
    assert "verifiers" in table
    assert "fifo" in table
    assert "edf" in table
