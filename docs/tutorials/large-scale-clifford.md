# Tutorial: Scale Clifford DQC & DQEC to 64–512+ qubits with Stim

The default `reference` backend uses an exact $O(2^n)$ NumPy statevector register,
which supports arbitrary non-Clifford gates (`T`, `QFT`, `HEA`, `CHSH`, `BQC`) up to
roughly 10–14 simultaneous live qubits. For large-scale Clifford workloads —
distributed GHZ/graph-state circuits, distributed QEC syndrome extraction,
multipartite GHZ protocols, QKD, and nested DEJMPS purification — install the optional
`stim` extra to swap in the $O(n^2)$ `StabilizerBackend`.

## 1. Install `qnetbench[stim]`

`stim` has no numpy conflict with the core suite or SeQUeNCe:

```bash
pip install "qnetbench[stim]"
```

Try it immediately from the CLI on any Clifford benchmark:

```bash
qnetbench run dqc_ghz10 --backend stabilizer
qnetbench run distributed_syndrome --backend stabilizer --link-noise dephasing
qnetbench run nested_purification --backend stabilizer
```

## 2. Scale DQC to 64, 128, and 512 qubits in milliseconds

Build large mirror Clifford circuits with `qnetbench.circuits` (`ghz(n)` or
`graph_state(n)`), register them with `register_app`, and execute on
`backend="stabilizer"`:

```python
import time

from qnetbench.apps import DQC, register_app
from qnetbench.circuits import ghz, graph_state
from qnetbench.harness import run_once
from qnetbench.metrics import compute_report
from qnetbench.topology import LinkModel, line2

perfect = line2(link=LinkModel(attempt_latency=1e-3, link_fidelity=1.0, fidelity_std=0.0))

for label, circuit in [
    ("ghz64", ghz(64)),
    ("graph64", graph_state(64)),
    ("ghz128", ghz(128)),
    ("ghz512", ghz(512)),
]:
    name = register_app(DQC(circuit), replace=True)
    t0 = time.perf_counter()
    rep = compute_report(run_once(name, seed=0, backend="stabilizer", topology=perfect))
    dt_ms = (time.perf_counter() - t0) * 1000.0
    print(f"{label:8s} pairs={rep.n_delivered:4d}  utility={rep.app_utility:.3f}  time={dt_ms:6.1f} ms")
```

Because `StabilizerRegister` recycles Stim tableau slots whenever qubits are measured
or freed, long sequential Clifford runs stay bounded in memory while keeping exact
quantum correlations.

## 3. Sweep link noise shapes and staleness on DQEC and purification

`StabilizerBackend` inherits `ReferenceBackend`'s timing, Bell-diagonal link noise
(`depolarizing`, `dephasing`, `bit_flip`), staleness (`pair_age` / `coherence_time`),
and held-qubit memory models:

```python
from qnetbench.harness import run_once
from qnetbench.metrics import compute_report
from qnetbench.topology import LinkModel, line2

for noise in ("depolarizing", "dephasing", "bit_flip"):
    topo = line2(link=LinkModel(1e-3, link_fidelity=0.90, fidelity_std=0.0, noise=noise))
    rep_syn = compute_report(run_once("distributed_syndrome", seed=0, backend="stabilizer", topology=topo))
    rep_pur = compute_report(run_once("nested_purification", seed=0, backend="stabilizer", topology=topo))
    print(f"{noise:13s} | syndrome={rep_syn.app_utility:.3f}  nested_purification={rep_pur.app_utility:.3f}")
```

Staleness sweeps also work directly on `backend="stabilizer"`:

```python
for age in (0.0, 0.005, 0.02, 0.05):
    rep = compute_report(
        run_once(
            "distributed_syndrome",
            seed=0,
            backend="stabilizer",
            topology=line2(link=LinkModel(1e-3, 1.0, 0.0)),
            pair_age=age,
            coherence_time=0.01,
        )
    )
    print(f"pair_age={age*1000:4.1f} ms -> utility={rep.app_utility:.3f}")
```

## 4. Handling non-Clifford circuits cleanly

`StabilizerRegister` supports `I`, `X`, `Y`, `Z`, `H`, `S`, `CNOT`, `CZ`, and
`RX`/`RY`/`RZ` at integer multiples of $\pi/2$. If an application executes a
non-Clifford gate (such as `T` or `RY(pi/4)` in `chsh`, `bqc`, `teleportation`,
`ghz_magnetometry`, `quantum_vlbi`, or `dqc_qft*`), the backend fails loudly with a
clear `ValueError` instead of silently approximating:

```python
from qnetbench.backends.reference.engine import ApplicationFailure
from qnetbench.harness import run_once

try:
    run_once("dqc_qft4", backend="stabilizer")
except ApplicationFailure as exc:
    print(exc.__cause__)
```

Use `--backend reference` for non-Clifford workloads, and `--backend stabilizer` when
scaling Clifford DQC, DQEC, QKD, or multipartite GHZ protocols to large qubit counts.

## Next

- Load external Qiskit / MQT Bench circuits in
  [Load any distributed circuit](distributed-circuits.md).
- See [Backends](../guide/backends.md) for the full comparison of all five backends.
