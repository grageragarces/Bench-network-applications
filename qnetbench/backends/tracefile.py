"""Dependency-free trace-file backend for replaying external or hardware link logs.

Lets users benchmark any qnetbench application against recorded entanglement
deliveries from real hardware experiments or external simulators (QuISP,
NetQASM, Aliro, etc.) without writing a custom Python `ReplayBackend` subclass.

Supported formats (auto-detected by file suffix or selected via ``file_format``):

- **JSONL** (``.jsonl`` / ``.ndjson``): one JSON object per line with either
  ``dt`` (inter-arrival seconds) or ``t`` (monotonically non-decreasing delivery
  timestamp), plus ``fidelity`` (or ``actual_fidelity``). Standard qnetbench
  trace files are accepted directly: lines with ``"kind": "ent_delivered"`` are
  extracted automatically. Optional ``edge`` (``["u", "v"]`` or ``"u-v"``) or
  ``src``/``dst`` route records to specific topology edges, and optional
  4-element ``weights`` carries Bell-diagonal ``(Φ+, Ψ+, Φ-, Ψ-)`` weights.
- **CSV** (``.csv``): header row containing ``dt`` or ``t``, ``fidelity`` (or
  ``actual_fidelity``), optional ``edge`` or ``src``/``dst``, and optional
  ``w_phi_plus, w_psi_plus, w_phi_minus, w_psi_minus``.
"""

from __future__ import annotations

import csv
import json
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from qnetbench.api.types import NodeId
from qnetbench.backends.reference.link import BellWeights
from qnetbench.backends.replay import ReplayBackend, Supply
from qnetbench.policies.base import Policy
from qnetbench.topology import Edge, Topology

BACKEND_NAME = "tracefile"
TraceFormat = Literal["jsonl", "csv"]

_WEIGHT_COLS = ("w_phi_plus", "w_psi_plus", "w_phi_minus", "w_psi_minus")


def _parse_float(raw: object, name: str, lineno: int) -> float:
    if isinstance(raw, bool):
        raise ValueError(f"line {lineno}: {name} must be a number, got {raw!r}")
    try:
        val = float(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"line {lineno}: invalid {name} {raw!r}") from exc
    if not math.isfinite(val):
        raise ValueError(f"line {lineno}: {name} must be finite, got {val!r}")
    return val


def _parse_edge(record: Mapping[str, Any], lineno: int) -> Edge | None:
    if "edge" in record and record["edge"] not in (None, ""):
        raw = record["edge"]
        if isinstance(raw, list) and len(raw) == 2:
            u, v = str(raw[0]).strip(), str(raw[1]).strip()
        elif isinstance(raw, str):
            sep = "-" if "-" in raw else ("," if "," in raw else None)
            if sep is None:
                raise ValueError(f"line {lineno}: edge string must be 'u-v' or 'u,v', got {raw!r}")
            parts = [p.strip() for p in raw.split(sep, 1)]
            u, v = parts[0], parts[1]
        else:
            raise ValueError(f"line {lineno}: invalid edge specifier {raw!r}")
        if not u or not v or u == v:
            raise ValueError(
                f"line {lineno}: edge endpoints must be two distinct nodes, got {raw!r}"
            )
        return frozenset((u, v))

    src = record.get("src")
    dst = record.get("dst")
    if src not in (None, "") or dst not in (None, ""):
        if src in (None, "") or dst in (None, ""):
            raise ValueError(f"line {lineno}: both 'src' and 'dst' must be provided together")
        u, v = str(src).strip(), str(dst).strip()
        if u == v:
            raise ValueError(f"line {lineno}: src and dst must be distinct, got {u!r}")
        return frozenset((u, v))
    return None


def _parse_weights(record: Mapping[str, Any], lineno: int) -> BellWeights | None:
    if "weights" in record and record["weights"] not in (None, ""):
        raw = record["weights"]
        if not isinstance(raw, list) or len(raw) != 4:
            raise ValueError(f"line {lineno}: weights must be a 4-element list, got {raw!r}")
        vals = tuple(_parse_float(w, "weights", lineno) for w in raw)
    elif any(col in record and record[col] not in (None, "") for col in _WEIGHT_COLS):
        if not all(col in record and record[col] not in (None, "") for col in _WEIGHT_COLS):
            raise ValueError(f"line {lineno}: all four {_WEIGHT_COLS} columns must be populated")
        vals = tuple(_parse_float(record[col], col, lineno) for col in _WEIGHT_COLS)
    else:
        return None

    if any(w < 0.0 for w in vals) or sum(vals) <= 0.0:
        raise ValueError(
            f"line {lineno}: Bell weights must be non-negative with positive sum, got {vals!r}"
        )
    return (vals[0], vals[1], vals[2], vals[3])


def _detect_format(path: Path, explicit: TraceFormat | None) -> TraceFormat:
    if explicit is not None:
        if explicit not in ("jsonl", "csv"):
            raise ValueError(f"file_format must be 'jsonl' or 'csv', got {explicit!r}")
        return explicit
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return "csv"
    if suffix in (".jsonl", ".ndjson", ".json"):
        return "jsonl"
    raise ValueError(
        f"cannot infer trace format from {path.name!r}; use .jsonl/.csv or pass file_format="
    )


def _read_records(path: Path, fmt: TraceFormat) -> list[tuple[int, dict[str, Any]]]:
    if not path.is_file():
        raise FileNotFoundError(f"trace supply file not found: {path}")

    out: list[tuple[int, dict[str, Any]]] = []
    if fmt == "jsonl":
        with path.open("r", encoding="utf-8") as fh:
            raw_rows: list[tuple[int, dict[str, Any]]] = []
            for lineno, line in enumerate(fh, start=1):
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    obj = json.loads(stripped)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{path}:{lineno}: invalid JSON: {exc}") from exc
                if not isinstance(obj, dict):
                    raise ValueError(
                        f"{path}:{lineno}: expected JSON object, got {type(obj).__name__}"
                    )
                raw_rows.append((lineno, obj))

        # Native qnetbench trace compatibility: if records carry a `kind` event discriminator,
        # extract `ent_delivered` events (ignoring headers, measurements, classical msgs, etc.).
        if any("kind" in obj for _, obj in raw_rows):
            for lineno, obj in raw_rows:
                if obj.get("kind") == "ent_delivered":
                    out.append((lineno, obj))
        else:
            out = raw_rows
        return out

    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            return []
        for lineno, row in enumerate(reader, start=2):
            if not any((v or "").strip() for v in row.values()):
                continue
            out.append((lineno, dict(row)))
    return out


def _build_supply(
    rows: list[tuple[int, dict[str, Any]]],
    classical_latency: float,
    source_name: str,
) -> Supply:
    if not rows:
        raise ValueError(f"{source_name}: trace supply contains no delivery records")

    inter_arrivals: list[float] = []
    fidelities: list[float] = []
    weights_list: list[BellWeights] = []
    saw_weights: bool | None = None
    timing_mode: Literal["dt", "t"] | None = None
    prev_t = 0.0

    for lineno, rec in rows:
        has_dt = "dt" in rec and rec["dt"] not in (None, "")
        has_t = "t" in rec and rec["t"] not in (None, "")
        if not has_dt and not has_t:
            raise ValueError(f"{source_name}:{lineno}: record must provide 'dt' or 't'")

        row_mode: Literal["dt", "t"] = "dt" if has_dt else "t"
        if timing_mode is None:
            timing_mode = row_mode
        elif timing_mode != row_mode:
            raise ValueError(
                f"{source_name}:{lineno}: cannot mix 'dt' and 't' records in the same stream"
            )

        if row_mode == "dt":
            dt = _parse_float(rec["dt"], "dt", lineno)
            if dt < 0.0:
                raise ValueError(f"{source_name}:{lineno}: dt must be >= 0, got {dt}")
            inter_arrivals.append(dt)
        else:
            t = _parse_float(rec["t"], "t", lineno)
            if t < 0.0:
                raise ValueError(f"{source_name}:{lineno}: timestamp t must be >= 0, got {t}")
            if inter_arrivals and t < prev_t:
                raise ValueError(
                    f"{source_name}:{lineno}: timestamps must be non-decreasing "
                    f"(got {t} after {prev_t})"
                )
            inter_arrivals.append(t - prev_t)
            prev_t = t

        fid_raw = rec.get("fidelity")
        if fid_raw in (None, ""):
            fid_raw = rec.get("actual_fidelity")
        if fid_raw in (None, ""):
            raise ValueError(
                f"{source_name}:{lineno}: record must provide 'fidelity' or 'actual_fidelity'"
            )
        fid = _parse_float(fid_raw, "fidelity", lineno)
        if not (0.0 <= fid <= 1.0):
            raise ValueError(f"{source_name}:{lineno}: fidelity must be in [0, 1], got {fid}")
        fidelities.append(fid)

        w = _parse_weights(rec, lineno)
        if saw_weights is None:
            saw_weights = w is not None
        elif saw_weights != (w is not None):
            raise ValueError(
                f"{source_name}:{lineno}: either all records or none must specify Bell weights"
            )
        if w is not None:
            weights_list.append(w)

    return Supply(
        inter_arrivals=inter_arrivals,
        fidelities=fidelities,
        classical_latency=classical_latency,
        weights=weights_list if saw_weights else None,
    )


def load_supply(
    path: str | Path,
    *,
    classical_latency: float = 1e-3,
    file_format: TraceFormat | None = None,
) -> Supply | dict[Edge, Supply]:
    """Load an entanglement `Supply` (or per-edge `dict[Edge, Supply]`) from JSONL or CSV.

    If records include ``edge`` (or ``src``/``dst``), returns a mapping keyed by
    undirected `Edge` (`frozenset((u, v))`). Otherwise returns a single `Supply`.
    """
    file_path = Path(path)
    fmt = _detect_format(file_path, file_format)
    rows = _read_records(file_path, fmt)
    if not rows:
        raise ValueError(f"{file_path}: trace supply contains no delivery records")

    grouped: dict[Edge | None, list[tuple[int, dict[str, Any]]]] = {}
    for lineno, rec in rows:
        edge = _parse_edge(rec, lineno)
        grouped.setdefault(edge, []).append((lineno, rec))

    if None in grouped and len(grouped) > 1:
        raise ValueError(
            f"{file_path}: cannot mix edge-tagged and untagged records in the same trace file"
        )
    if None in grouped:
        return _build_supply(grouped[None], classical_latency, str(file_path))

    return {
        edge: _build_supply(edge_rows, classical_latency, f"{file_path}[{sorted(edge)}]")
        for edge, edge_rows in grouped.items()
        if edge is not None
    }


class TraceFileBackend(ReplayBackend):
    """Replay external simulator or hardware entanglement delivery logs through qnetbench."""

    backend_name: str = BACKEND_NAME

    def __init__(
        self,
        topology: Topology,
        seed: int,
        arbitration: str = "native",
        policy: Policy | None = None,
        *,
        trace_path: str | Path | Mapping[Edge, str | Path],
        classical_latency: float | None = None,
        loop: bool = False,
        file_format: TraceFormat | None = None,
    ) -> None:
        self.trace_path = trace_path
        self.classical_latency_override = classical_latency
        self.file_format = file_format
        self._loaded_single: Supply | None = None
        self._loaded_edges: dict[Edge, Supply] = {}

        if isinstance(trace_path, Mapping):
            for edge, edge_path in trace_path.items():
                key = frozenset(edge)
                delay = (
                    classical_latency
                    if classical_latency is not None
                    else topology.links[key].attempt_latency
                    if key in topology.links
                    else 1e-3
                )
                loaded = load_supply(edge_path, classical_latency=delay, file_format=file_format)
                if isinstance(loaded, dict):
                    if key not in loaded:
                        raise ValueError(
                            f"trace file {edge_path} does not contain edge {sorted(key)}"
                        )
                    self._loaded_edges[key] = loaded[key]
                else:
                    self._loaded_edges[key] = loaded
        else:
            default_delay = (
                classical_latency
                if classical_latency is not None
                else next(iter(topology.links.values())).attempt_latency
                if topology.links
                else 1e-3
            )
            loaded = load_supply(
                trace_path, classical_latency=default_delay, file_format=file_format
            )
            if isinstance(loaded, dict):
                self._loaded_edges = loaded
            else:
                self._loaded_single = loaded

        super().__init__(topology, seed=seed, arbitration=arbitration, policy=policy, loop=loop)

    def _make_supply(self, node: NodeId, peer: NodeId) -> Supply:
        edge = frozenset((node, peer))
        link = self.topology.link(node, peer)
        delay = (
            self.classical_latency_override
            if self.classical_latency_override is not None
            else link.attempt_latency
        )
        if edge in self._loaded_edges:
            base = self._loaded_edges[edge]
        elif self._loaded_single is not None:
            base = self._loaded_single
        else:
            raise ValueError(
                f"tracefile supply is missing edge {sorted(edge)} "
                f"(available edges: {[sorted(e) for e in self._loaded_edges]})"
            )
        if base.classical_latency == delay:
            return base
        return Supply(
            inter_arrivals=list(base.inter_arrivals),
            fidelities=list(base.fidelities),
            classical_latency=delay,
            weights=list(base.weights) if base.weights is not None else None,
        )
