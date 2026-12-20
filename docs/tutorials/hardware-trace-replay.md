# Tutorial: Replay your own hardware or simulator link log

If you have entanglement delivery timestamps and fidelities from a lab experiment
(NV-center, trapped-ion, photonic heralded link) or an external simulator (QuISP,
NetQASM, Aliro, custom C++/Julia model), you do not need to write a Python backend
subclass to benchmark all 76 `qnetbench` applications against it.

`TraceFileBackend` (`--backend tracefile`) replays any JSONL or CSV delivery log
through the verified `ReplayBackend` engine with zero extra dependencies.

## 1. Try the bundled example log from the CLI

The repository ships a sample heralded link log at
`docs/examples/nv_link_supply.jsonl` (32 deliveries with realistic jitter around
2–7 ms and fidelities in 0.90–0.96). Run any benchmark against it with `--trace-loop`
if the app needs more pairs than the capture contains:

```bash
qnetbench run distributed_gate \
    --backend tracefile \
    --trace-file docs/examples/nv_link_supply.jsonl \
    --trace-loop

qnetbench run distributed_syndrome \
    --backend tracefile \
    --trace-file docs/examples/nv_link_supply.jsonl \
    --trace-loop --json
```

## 2. Format your own JSONL or CSV log

### Option A: JSONL with inter-arrival gaps (`dt`) or timestamps (`t`)

Each non-empty line is a JSON object carrying `fidelity` (in `[0, 1]`) and either
`dt` (gap since previous delivery, seconds `>= 0`) or `t` (monotonically
non-decreasing delivery timestamp, seconds `>= 0`):

```json
{"dt": 0.0021, "fidelity": 0.94}
{"dt": 0.0048, "fidelity": 0.92}
{"dt": 0.0017, "fidelity": 0.95}
```

### Option B: CSV with optional Bell-diagonal noise weights

If your hardware or simulator characterizes asymmetric phase vs. bit-flip error
rates (not just Werner depolarizing noise), include the four Bell-diagonal weights
$(\Phi^+, \Psi^+, \Phi^-, \Psi^-)$:

```python
from pathlib import Path
from qnetbench.harness import run_once
from qnetbench.metrics import compute_report

csv_path = Path("runs/dephased_link.csv")
csv_path.parent.mkdir(parents=True, exist_ok=True)
rows = ["dt,fidelity,w_phi_plus,w_psi_plus,w_phi_minus,w_psi_minus"]
for _ in range(64):
    # Pure dephasing: 85% Phi+, 15% Phi-, 0% Psi+/Psi-
    rows.append("0.0015,0.85,0.85,0.0,0.15,0.0")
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
print(f"Z-basis utility: {rep_z.app_utility:.3f}  |  X-basis utility: {rep_x.app_utility:.3f}")
```

Because `TraceFileBackend` passes `weights` straight through to the quantum register,
Z-basis `distributed_gate` stays at `1.000` under pure dephasing while X-basis
degrades — matching real physical phase noise.

## 3. Per-edge logs for multipartite and multi-hop topologies

To give each link its own delivery stream, tag records with `edge` (`["u", "v"]` or
`"u-v"`) or `src`/`dst` columns:

```python
import json
from pathlib import Path
from qnetbench.apps import get_app
from qnetbench.backends.tracefile import TraceFileBackend
from qnetbench.metrics import compute_report
from qnetbench.topology import star

per_edge = Path("runs/asymmetric_star.jsonl")
lines = []
for _ in range(40):
    lines.append(json.dumps({"edge": ["repeater", "alice"], "dt": 0.001, "fidelity": 0.99}))
    lines.append(json.dumps({"edge": ["repeater", "bob"], "dt": 0.004, "fidelity": 0.90}))
per_edge.write_text("\n".join(lines) + "\n", encoding="utf-8")

topo = star("repeater", ["alice", "bob"])
events = TraceFileBackend(topo, seed=0, trace_path=per_edge).run(
    get_app("entanglement_swap"),
    {"rounds": 16},
    {"repeater": "repeater", "alice": "alice", "bob": "bob"},
)
rep = compute_report(events)
print(f"mean_fidelity={rep.mean_fidelity:.3f}  utility={rep.app_utility:.3f}")
```

## 4. Round-trip replay an existing `qnetbench` trace

Any JSONL trace written by `qnetbench` (for instance from `traces/qkd.jsonl` or a
SeQUeNCe/NetSquid run) can be passed straight back into `TraceFileBackend` — it
automatically extracts the `ent_delivered` events and ignores headers, measurements,
and classical messages:

```python
from pathlib import Path
from qnetbench.harness import run_once
from qnetbench.metrics import compute_report
from qnetbench.trace import write_trace

ref_path = Path("runs/qkd_reference.jsonl")
ref_events = run_once("qkd", seed=0)
write_trace(ref_path, ref_events)

replayed = run_once("qkd", seed=0, backend="tracefile", supply_options={"trace_path": ref_path})
print("reference utility:", round(compute_report(ref_events).app_utility, 4))
print("replayed  utility:", round(compute_report(replayed).app_utility, 4))
```

## 5. Drive multi-tenant contention with a logged link

Pass `supply="tracefile"` to `run_tenants(...)` to test scheduling policies directly
against your hardware or simulator log:

```python
from qnetbench.tenancy import ExecutionModel, TenantSpec, application_utility, run_tenants

run = run_tenants(
    [
        TenantSpec("gate", "distributed_gate", {"reps": 16}),
        TenantSpec("qkd", "streaming_qkd", {"duration_s": 0.15}),
    ],
    arbitration="policy:edf",
    seed=0,
    supply="tracefile",
    supply_options={"trace_path": "docs/examples/nv_link_supply.jsonl", "loop": True},
    model=ExecutionModel(arrivals="closed_loop", aging="none"),
)
print({name: round(application_utility(tr), 3) for name, tr in run.traces.items()})
```

## Next

- See [Backends](../guide/backends.md) and [`qnetbench.backends`](../reference/backends.md)
  for `load_supply` and `TraceFileBackend` API details.
