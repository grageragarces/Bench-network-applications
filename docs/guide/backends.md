# Backends

An application is written once and never imports a simulator. The **backend** is
what supplies entanglement, applies the physics, and drives simulated time. You
choose it per run; optional dependencies are imported lazily, so the core install
needs none of them.

```bash
qnetbench run qkd --backend reference         # pure Python statevector, always available
qnetbench run dqc_ghz10 --backend stabilizer  # Stim Clifford backend (qnetbench[stim])
qnetbench run distributed_gate --backend tracefile --trace-file docs/examples/nv_link_supply.jsonl --trace-loop
qnetbench run qkd --backend sequence          # entanglement supplied by SeQUeNCe
qnetbench run qkd --backend netsquid          # entanglement supplied by NetSquid
```

| Backend | Install | Notes |
|---|---|---|
| `reference` | included | pure Python $O(2^n)$ statevector; supports all apps, link noise shapes, and pair aging |
| `stabilizer` | `pip install "qnetbench[stim]"` | Stim $O(n^2)$ Clifford tableau; supports pair aging & link noise; scales Clifford DQC/DQEC to 64–512+ qubits |
| `tracefile` | included | dependency-free replay of JSONL/CSV external simulator or hardware entanglement logs |
| `sequence` | `pip install "qnetbench[sequence]"` | SeQUeNCe physical supply; requires **numpy ≥ 2.3.5** |
| `netsquid` | register at [netsquid.org](https://netsquid.org), then `pip install --extra-index-url https://pypi.netsquid.org "qnetbench[netsquid]"` | NetSquid physical supply; requires **numpy < 2** |

!!! warning "One virtualenv per external discrete-event simulator"

    SeQUeNCe and NetSquid have contradictory numpy pins and cannot be installed
    together. Use `.venv` for one and `.venv-ns` for the other; see
    [Install](../install.md). `qnetbench[stim]` has no numpy conflict and installs
    cleanly alongside either core or SeQUeNCe.

## How the layering works

Only `ReferenceBackend` implements the execution engine. The simulator backends
(`sequence`, `netsquid`) are **supply** backends: the external simulator owns
entanglement-generation physics, and qnetbench replays its delivered-pair stream
through the same verified engine. The `stabilizer` backend swaps out the quantum
register inside `ReferenceBackend` (`StateRegister` protocol) from the NumPy
statevector `Register` to `StabilizerRegister` backed by `stim.TableauSimulator`.

```text
       application  ──────────────┐   (never imports a simulator)
                                  │
       qnetbench.api  ────────────┤   the portable shim
                                  │
    ┌──────────────────────────────▼──────────────────────────────┐
    │ ReferenceBackend — execution engine, classical channels,     │
    │ contract checking, trace emission, StateRegister seam        │
    │   ├── Register (pure-NumPy statevector, default)             │
    │   └── StabilizerRegister (Stim tableau, --backend stabilizer)│
    └──────────────┬───────────────────────────────┬───────────────┘
                   │                               │
          _sample_pairs()                   ReplayBackend
       (its own link model)              replays a Supply from …
                                     ┌───────────┴───────────┐
                                SeQUeNCe                 NetSquid
```

A `Supply` is just three things per edge: the gaps between deliveries, each pair's
fidelity, and the one-way classical delay. That is the entire seam a new simulator
has to fill — see [Extending the suite](../adopting.md#add-a-backend).

## `reference`

Pure Python, no dependencies beyond numpy. It carries an exact vectorized statevector
register for local quantum operations, a discrete-event engine for simulated time,
Bell-diagonal link noise (`depolarizing`, `dephasing`, `bit_flip`), optional held-qubit
memory decay, and the contract checking that produces `contract_violation` events.

It models **pair aging**, so [characterization](characterization.md) and the staleness
curves run on it:

```python
run_once("distributed_gate", pair_age=2e-3, coherence_time=1e-3)
```

## `stabilizer` (Stim)

`StabilizerBackend` shares `ReferenceBackend`'s timing, link noise, staleness, and
held-qubit memory models while replacing the $O(2^n)$ statevector with
`stim.TableauSimulator` ($O(n^2)$ memory, $O(n)$ gate cost, automatic slot recycling
on measurement).

- **What runs on it:** every Clifford protocol in the suite — QKD (`qkd`, `bb84`,
  `b92`, `six_state`, `multihop_qkd`, `mdi_qkd`), distributed gates & distillation
  (`distributed_gate`, `distillation`, `distilled_gate`), distributed QEC
  (`distributed_syndrome`), multipartite GHZ & switch protocols (`conference_key`,
  `leader_election`, `anonymous_transmission`, `byzantine_agreement`,
  `secret_sharing`, `threshold_secret_sharing`, `star_switch_routing`), crypto/memory
  (`oblivious_transfer`, `position_verification`, `shared_randomness`,
  `quantum_money`, `quantum_digital_signatures`), and Clifford DQC (`dqc_ghz*`,
  `dqc_graph*`).
- **Large-scale DQC:** 64-qubit `DQC(ghz(64))` and `DQC(graph_state(64))` run in
  ~15 ms (and 512-qubit circuits run cleanly in a fraction of a second):

```python
from qnetbench.apps import DQC, register_app
from qnetbench.circuits import ghz
from qnetbench.harness import run_once
from qnetbench.metrics import compute_report

name = register_app(DQC(ghz(64)), replace=True)
report = compute_report(run_once(name, backend="stabilizer", seed=0))
print(report.app_utility, report.n_delivered)
```

- **Non-Clifford gates:** executing `T` or a non-Clifford rotation (`RX`/`RY`/`RZ`
  at angles not an integer multiple of $\pi/2$, as in `chsh`, `clock_sync`, `bqc`,
  `teleportation`, `dqc_qft*`) raises a clear `ValueError` rather than silently
  approximating.

## `tracefile` (external & hardware link logs)

`TraceFileBackend` replays recorded entanglement deliveries from JSONL or CSV files
through `ReplayBackend` with zero extra dependencies — letting you benchmark any
application against hardware logs or external simulators (QuISP, NetQASM, Aliro, etc.)
without writing a custom backend subclass.

Each JSONL line (or CSV row) provides either `dt` (inter-arrival seconds) or `t`
(monotonically non-decreasing delivery timestamp) plus `fidelity` (or
`actual_fidelity`). Native qnetbench traces are accepted directly (`ent_delivered`
events are extracted automatically). Optional `edge` (`["u", "v"]` / `"u-v"`) or
`src`/`dst` fields route records to specific topology edges, and optional 4-element
`weights` (`w_phi_plus..w_psi_minus` in CSV) preserves Bell-diagonal noise shapes.

```bash
qnetbench run distributed_gate --backend tracefile \
    --trace-file docs/examples/nv_link_supply.jsonl --trace-loop
```

```python
from qnetbench.harness import run_once

events = run_once(
    "qkd",
    backend="tracefile",
    supply_options={"trace_path": "docs/examples/nv_link_supply.jsonl", "loop": True},
)
```

`tracefile` also works as `supply="tracefile"` in `run_tenants(...)`.

## `sequence` and `netsquid`

Both drive the real simulator inside `_make_supply` and extract its delivered-pair
stream. What changes between them is the entanglement-generation physics and its
timing; what does not change is the application, the local quantum operations, the
classical protocol, or the trace schema.

They do **not** model pair aging — asking for `pair_age` on them raises
`NotImplementedError` rather than silently ignoring it.

## Cross-backend equivalence

"Two independent backends or it does not count" is one of the suite's design goals,
and it is tested rather than asserted. Every application invariant that holds on the
reference backend must hold on the others, as a tolerance rather than an equality,
since the physics genuinely differs.

Determinism is what makes this testable at all: link sampling and quantum
measurement draw from **separate** RNG streams, so a replay backend — which draws no
link samples — still lands at the same measurement outcomes for a given seed as the
reference backend does.

## Choosing one

- **Developing an application, non-Clifford circuits, or characterization sweeps:**
  `reference`.
- **Large-scale Clifford DQC (16–512+ qubits) or multi-plaquette DQEC:** `stabilizer`.
- **A claim about a specific network technology's timing:** `sequence` or `netsquid`.
- **A portability claim:** run across backends and compare traces.

## API

`ReferenceBackend`, `StabilizerBackend`, `StabilizerRegister`, `NetworkServer`,
`SwitchServer`, `LinkServer`, `ReplayBackend`, and `Supply` are documented in the
[backends API reference](../reference/backends.md).
