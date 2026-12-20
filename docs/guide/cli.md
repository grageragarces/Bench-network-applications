# Command line

Installing the package puts a single `qnetbench` executable on your path, with seven
subcommands. Each one is a thin wrapper over a Python entry point, so anything the
CLI does is also available from a script — the Python equivalent is given under each
command.

```console
$ qnetbench --help
usage: qnetbench [-h] {run,list,characterize,spec,corpus,contention,score} ...

positional arguments:
  {run,list,characterize,spec,corpus,contention,score}
    run                 run one application and print its report
    list                list available apps and policies
    characterize        measure demand signatures (one app, or all core apps)
    spec                write the versioned trace + metric JSON Schemas
    corpus              write the published reference traces + manifest
    contention          compare scheduling policies on contended workload mixes
    score               evaluate scheduling policies on the five canonical multi-tenant scenarios
```

---

## `qnetbench run`

Execute one benchmark and print its report.

```console
$ qnetbench run --help
usage: qnetbench run [-h] [--backend BACKEND] [--arbitration ARBITRATION]
                     [--seed SEED] [--out OUT] [--json]
                     [--link-fidelity F] [--fidelity-std S] [--attempt-latency T]
                     [--link-noise {depolarizing,dephasing,bit_flip}]
                     [--min-fidelity F] [--latency-budget T]
                     [--staleness-tolerance T] [--priority P]
                     APP
```

| Option | Default | Meaning |
|---|---|---|
| `APP` | — | any name from `qnetbench list --all` |
| `--backend` | `reference` | `reference`, `stabilizer`, `tracefile`, `sequence`, or `netsquid` |
| `--trace-file PATH` | — | JSONL or CSV entanglement delivery log for `--backend tracefile` |
| `--trace-loop` | off | wrap around `--trace-file` from the start if a run needs more pairs |
| `--arbitration` | `native` | `native`, or `policy:<name>` (recorded in the trace; single apps have no contention) |
| `--seed` | `0` | seeds every RNG in the run; runs are deterministic in it |
| `--out PATH` | — | also write the run's JSONL trace to `PATH` |
| `--json` | off | print the report as JSON instead of the text rendering |
| `--link-fidelity`, `--fidelity-std` | `0.95`, `0.01` | mean and spread of delivered fidelity, on every link of the default topology |
| `--attempt-latency` | `0.001` | seconds per delivered pair on the reference/stabilizer backends; simulator backends use it as classical delay |
| `--link-noise` | `depolarizing` | Bell-diagonal noise shape: `depolarizing` (Werner), `dephasing` ($\Phi^-$), or `bit_flip` ($\Psi^+$) |
| `--min-fidelity`, `--latency-budget`, `--staleness-tolerance`, `--priority` | the application's own | replace that contract field on every entanglement request; a latency budget also clears the application's own deadline |

```bash
qnetbench run qkd
qnetbench run distributed_syndrome --link-noise dephasing
qnetbench run dqc_ghz10 --backend stabilizer
qnetbench run dqc_qft8 --backend sequence --seed 3
qnetbench run distributed_gate --out run.jsonl --json
qnetbench run qkd --link-fidelity 0.99 --min-fidelity 0.85
```

An unknown app name or an out-of-range contract exits `2` with the reason on stderr. An
application that raises exits `1`, naming the role and the error. An unknown backend or a
missing simulator extra raises with the install command you need.

**Python equivalent:**

```python
from qnetbench.harness import run_once
from qnetbench.metrics import compute_report, render

events = run_once("bqc", seed=0, backend="reference", arbitration="policy:edf")
print(render(compute_report(events)))
```

See [Running benchmarks](running.md) for the arguments `run_once` accepts that the
CLI does not expose (other topologies, per-run config, pair aging).

---

## `qnetbench list`

Print the available benchmarks, policies, and canonical scoring scenarios.

```bash
qnetbench list          # the 27 core protocols + 6 policies + 5 scenarios
qnetbench list --all    # the full 76-entry catalog
```

The **core** is the set of distinct protocols that CI, the reference corpus and the
cross-backend equivalence suite all iterate. The **catalog** adds the generated
distributed-circuit instances and the contributed protocols; every catalog entry is
runnable by name. See [Applications](applications.md).

**Python equivalent:**

```python
from qnetbench.apps import available_apps, catalog_apps
from qnetbench.policies import available_policies
from qnetbench.scenarios import available_scenarios

len(available_apps())   # 27
len(catalog_apps())     # 76
available_policies()    # ['edf', 'fidelity_aware', 'fidelity_first', 'fifo', 'max_matching', 'shortest_path']
available_scenarios()   # ['deadline_heavy', 'fidelity_heavy', 'verifiers', 'gates', 'switch']
```

---

## `qnetbench score`

Evaluate one or more scheduling policies (built-in names or `module.path:Object` specs)
on the five canonical multi-tenant scenarios (`deadline_heavy`, `fidelity_heavy`,
`verifiers`, `gates`, `switch`) alongside the built-in baselines (`fifo`,
`fidelity_first`, `edf`).

```console
$ qnetbench score --help
usage: qnetbench score [-h] [--policy SPEC] [--scenario NAME] [--seeds N]
                       [--supply {reference,sequence,netsquid}]
                       [--no-baselines] [--json]
```

| Option | Default | Meaning |
|---|---|---|
| `--policy SPEC` | built-in baselines | policy name or `module.path:Object` (repeatable) |
| `--scenario NAME` | all 5 scenarios | filter to one or more canonical scenarios (repeatable) |
| `--seeds N` | scenario default | override the number of seeds averaged per scenario |
| `--supply` | `reference` | entanglement supply backend (`reference`, `sequence`, or `netsquid`) |
| `--no-baselines` | off | evaluate only the explicitly passed `--policy` specs |
| `--json` | off | emit machine-readable JSON scores |

```bash
qnetbench score --policy mypkg.sched:MyPolicy
qnetbench score --policy mypkg.sched:MyPolicy --scenario verifiers --scenario switch --seeds 16
qnetbench score --policy mypkg.sched:MyPolicy --no-baselines --json
```

**Python equivalent:**

```python
from qnetbench.scenarios import render_scores, score_policies

scores = score_policies(["fifo", "edf", "mypkg.sched:MyPolicy"], scenarios=["verifiers"], seeds=16)
print(render_scores(scores))
```

---

## `qnetbench characterize`

Measure demand signatures and print the cross-application table.

```console
$ qnetbench characterize --help
usage: qnetbench characterize [-h] [--seeds SEEDS] [--out OUT] [--latex] [APP]
```

| Option | Default | Meaning |
|---|---|---|
| `APP` | all core apps | characterize just this one |
| `--seeds N` | `32` | seeds averaged per sweep point |
| `--out DIR` | — | write per-app signature + curve JSON, `table.txt`, `table.tex`, and a provenance `manifest.json` |
| `--latex` | off | print the table as a booktabs `tabular` |

```bash
qnetbench characterize qkd              # one app, fast
qnetbench characterize                  # all 27 (minutes: it sweeps fidelity and age)
qnetbench characterize --out sig/       # + machine-readable curves and tables
```

!!! tip "This one is slow on purpose"

    Characterizing all 27 applications runs each of them across a swept fidelity
    range and a swept pair age, at 32 seeds per point, with bisection refinement
    around each crossing. Use `--seeds 4` while iterating, and the default for
    anything you intend to publish.

Writing to `--out` stamps the directory with a manifest *before* the run, so a run
that dies half way leaves a manifest saying so rather than a directory that looks
finished. See [Characterization](characterization.md).

**Python equivalent:**

```python
from qnetbench.characterize import characterize_app, render_table

signature, curves = characterize_app("qkd", seeds=range(8))
print(render_table([signature]))
```

---

## `qnetbench spec`

Regenerate the versioned trace and metric JSON Schemas from the pydantic models.

```bash
qnetbench spec                  # writes into docs/specs/
qnetbench spec --out /tmp/spec
```

The schemas are generated, never hand-written, and a test regenerates and diffs
them — so the committed contract cannot drift from the code. See the
[trace and metric spec](../specs/README.md).

**Python equivalent:**

```python
from qnetbench.spec import trace_json_schema, metric_json_schema, write_specs

write_specs("docs/specs")
```

---

## `qnetbench corpus`

Run every core application once and write the published reference traces plus a
checksummed manifest.

```bash
qnetbench corpus                        # writes into traces/
qnetbench corpus --out /tmp/corpus --seed 1
qnetbench corpus --check                # regenerate traces/ here and compare; writes nothing
```

The manifest records the spec version, the seed, the environment, and each trace's
`sha256` and event count. This is what lets a third-party scheduler paper consume the
suite's workloads without installing anything. `--check` separates byte-identical traces
from those differing only by float rounding, and exits `1` on anything else. See
[Traces](traces.md#reproducibility).

**Python equivalent:**

```python
from qnetbench.spec import check_reference_corpus, generate_reference_corpus

manifest = generate_reference_corpus("traces", seed=0)
check = check_reference_corpus("traces")
```

---

## `qnetbench contention`

Compare the scheduling policies on two contended workload mixes, replicated over
independent arrival draws (queueing model).

```console
$ qnetbench contention
32 independent arrival draws, 100 requests per tenant, 160 pairs/s,
link fidelity 0.99, coherence time 0.25 s

contract satisfaction, mean ± std across draws (* = highest mean)
policy               deadline_heavy     fidelity_heavy
------------------------------------------------------
fifo                 0.507 ± 0.107      0.589 ± 0.044
fidelity_first       0.507 ± 0.107      0.683 ± 0.060*
edf                  0.809 ± 0.012*     0.550 ± 0.098
separation                17.4 s.e.          10.3 s.e.

worst-served application, mean satisfaction
policy               deadline_heavy     fidelity_heavy
------------------------------------------------------
fifo                          0.449              0.208
fidelity_first                0.449              0.212
edf                           0.045              0.127

The mixes share no best policy in 32 of 32 draws.
```

| Option | Default | Meaning |
|---|---|---|
| `--capacity` | `160` | link capacity, pairs/s |
| `--coherence-time` | `0.25` | seconds |
| `--link-fidelity` | `0.99` | fidelity of a pair served without waiting |
| `--draws` | `32` | independent arrival draws |
| `--requests` | `100` | requests per tenant |

To vary the mixes or burstiness, drive [`qnetbench.contention`](contention.md) from
Python.

**Python equivalent:**

```python
from qnetbench.contention import render_replicated, replicated_experiment

print(render_replicated(replicated_experiment(capacity=140.0)))
```

---

## Exit codes

| Code | Meaning |
|---|---|
| `0` | success |
| `1` | an application raised, or `corpus --check` found a real difference |
| `2` | unknown application/scenario/policy name, or an invalid contract or option |

Anything else propagates as a Python traceback, such as a missing simulator extra or an
unknown backend.
