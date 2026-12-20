# qnetbench

A benchmark suite and workload-characterization framework for **quantum-network
applications** — the SPEC/TPC/YCSB equivalent for the quantum internet.

Every scheduler, router and API paper in this field is evaluated on a workload its
own authors built, almost always QKD plus one bespoke toy, so no two results are
comparable. qnetbench fixes the substrate rather than the schedulers: a curated set
of protocols written once against a portable API, run unchanged across simulator
backends, emitting a versioned trace that any third-party tool can consume.

```bash
pip install qnetbench
qnetbench run qkd
```

## What is in the box

| Layer | What you get |
|---|---|
| **27 core protocols** | QKD variants, BQC, distributed gates, distillation, GHZ multipartite protocols, repeater chains, DQC — one per distinct demand class |
| **76-entry catalog** | the 27 core + 39 generated distributed-circuit instances + 10 contributed protocols (`tie_audit`, `star_switch_routing`, `distributed_syndrome`, `mdi_qkd`, `quantum_money`, `quantum_digital_signatures`, `streaming_qkd`, `ghz_magnetometry`, `quantum_vlbi`, `nested_purification`); unbounded via the circuit generator |
| **5 backends** | `reference` (pure Python, always available), `stabilizer` (optional Stim Clifford backend for 64–512+ qubit DQC & DQEC), `tracefile` (dependency-free JSONL/CSV hardware & external simulator log replay), `sequence` (SeQUeNCe), `netsquid` (NetSquid) |
| **6 built-in policies** | `fifo`, `fidelity_first`, `edf` (single-link & star-switch) plus `shortest_path`, `fidelity_aware`, and `max_matching` (multi-hop routing), evaluated on 5 canonical scenarios via `qnetbench score` |
| **Multi-hop & multipartite tenancy** | `chain`, `ring`, `grid`, `dumbbell`, and custom `graph` topologies with `NetworkServer` swapping and `{role: node}` placement for 2-, 3-, 4-, and 5-party concurrent tenants |
| **Characterization** | a measured demand signature per application: burstiness, classical coupling, deadline-criticality, fidelity and staleness curves |
| **A versioned trace** | JSONL with a JSON Schema, plus a checksummed reference corpus |

## Why contracts matter

Run several tenants against one oversubscribed link and which scheduling policy comes
out best depends on the workload, the contracts and the metric:

```console
$ qnetbench contention
contract satisfaction, mean ± std across draws (* = highest mean)
policy               deadline_heavy     fidelity_heavy
------------------------------------------------------
fifo                 0.507 ± 0.107      0.589 ± 0.044
fidelity_first       0.507 ± 0.107      0.683 ± 0.060*
edf                  0.809 ± 0.012*     0.550 ± 0.098

worst-served application, mean satisfaction
policy               deadline_heavy     fidelity_heavy
------------------------------------------------------
fifo                          0.449              0.208
fidelity_first                0.449              0.212
edf                           0.045              0.127
```

EDF leads the deadline-heavy mix on aggregate satisfaction by serving its deadline
tenants first, and it comes last there on the worst-served application. See
[Contention](guide/contention.md), [Concurrent & multipartite tenancy](guide/tenancy.md),
and `qnetbench score` in [Arbitration and routing](guide/policies.md).

## Where to go next

- **New here** — [Install](install.md), then the [Quickstart](quickstart.md).
- **Running experiments** — the [command line](guide/cli.md) and [`run_once`](guide/running.md).
- **Multi-hop & multi-tenant networks** — [Topologies and links](guide/topologies.md),
  [Arbitration and routing](guide/policies.md), and [Concurrent & multipartite tenancy](guide/tenancy.md).
- **Understanding the output** — [metrics](guide/metrics.md) and [traces](guide/traces.md).
- **Hands-on tutorials:**
  - [Load any distributed circuit](tutorials/distributed-circuits.md)
  - [Write, route, and score a custom policy](tutorials/custom-policy-and-routing.md)
  - [Multipartite & open-loop contention on multi-hop networks](tutorials/multipartite-tenancy.md)
  - [Replay your own hardware or simulator link log](tutorials/hardware-trace-replay.md)
  - [Scale Clifford DQC & DQEC to 64–512+ qubits with Stim](tutorials/large-scale-clifford.md)
- **Extending the suite** — [add an application or a backend](adopting.md).
- **Every symbol** — the [API reference](reference/index.md), generated from the source docstrings.

## Design commitments

These are load-bearing, and everything else follows from them:

1. **An application never imports a simulator.** It talks to the portable API shim
   in [`qnetbench.api`](reference/api.md) only. If the shim leaks simulator
   concepts, comparability dies.
2. **Demand is declarative.** Every request for entanglement carries a
   [`Demand`](reference/api.md#qnetbench.api.types.Demand) contract — minimum
   fidelity, latency budget, deadline, staleness tolerance, priority. Schedulers
   read contracts; metrics score violations of them.
3. **Everything observable is a trace.** Metrics are computed *from* the JSONL,
   never inline, so a third party reproduces our numbers without importing our
   code.
4. **Two independent backends or it does not count.** Cross-backend equivalence is
   a tested deliverable, not an aspiration.
5. **Runs are deterministic in their seed.** `(app, seed, backend, topology)`
   reproduces byte for byte in the same environment, and across environments up to
   float rounding. See [Traces](guide/traces.md#reproducibility).
