# Changelog

All notable changes to `qnetbench` are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[semantic versioning](https://semver.org/) — with the caveat below.

## Three version numbers, on purpose

The package version is **not** the same as the two contract versions, and they move
independently:

| Version | Where | What it promises |
|---|---|---|
| package (`qnetbench.__version__`, `pyproject.toml`) | the distribution | the usual semver promise about the Python API |
| `API_VERSION` (`qnetbench.api`) | the portable shim | the surface an application programs against |
| `SCHEMA_VERSION` / `SPEC_VERSION` (`qnetbench.trace`, `qnetbench.spec`) | the JSONL wire format | the contract a third-party trace consumer depends on |

A package release may leave both contracts untouched, and usually should. The
contract versions travel in the data — every trace's `run_header` carries both — so
a consumer checks compatibility from the file rather than from this document.

---

## [1.3.0] — 2026-12-20

Contracts are unchanged (API and trace schema 0.3.0).

### Added

- **Dependency-free `TraceFileBackend` (`--backend tracefile`, `supply="tracefile"`):**
  Replays external simulator or hardware entanglement delivery logs (JSONL or CSV with `dt`/`t`,
  `fidelity`, optional per-edge routing, optional Bell-diagonal `weights`, and optional `loop=True`),
  and natively extracts `ent_delivered` events from generated qnetbench traces for direct round-trip
  replay. Ships with an example link log at `docs/examples/nv_link_supply.jsonl` and CLI flags
  `--trace-file` / `--trace-loop` (#32, #38).
- **Four new contributed benchmarks (catalog expanded to 76 entries / 10 contributed protocols):**
  - `streaming_qkd`: open-loop time-windowed QKD (`duration_s`, optional `target_rate_hz`,
    `max_rounds`, steady-state `key_rate_hz`) eliminating early-finishing bias in multi-tenant
    contention (#34, #39).
  - `ghz_magnetometry`: 4-party Heisenberg-scaled GHZ $X^{\otimes 4}$ phase estimation (`hub` +
    3 sensors) with steep fidelity and held-qubit dephasing sensitivity (#35, #40).
  - `quantum_vlbi`: entanglement-assisted long-baseline interferometry driven by Poisson-arriving
    sky photons under hard `simultaneity_window` deadlines, extracting complex visibility $V e^{i\phi}$
    (#35, #40).
  - `nested_purification`: recursive $k$-level adaptive DEJMPS recurrence with retry-on-failure,
    state-dependent burstiness, and held-qubit memory pressure on surviving intermediate pairs; pure
    Clifford across `reference`, `stabilizer`, and `sequence` (#36, #41).
- **Automated release & documentation workflows:**
  Added `.github/workflows/publish.yml` (PyPI OIDC Trusted Publishing on GitHub Release) and
  `.github/workflows/docs.yml` (strict `mkdocs build --strict` on PRs and automatic `gh-pages`
  deployment on pushes to `main`; #33, #37).

---

## [1.2.0] — 2026-12-18

Contracts are unchanged (API and trace schema 0.3.0).

### Added

- **Optional Stim Clifford/stabilizer backend (`qnetbench[stim]`, `--backend stabilizer`):**
  Extracts a `StateRegister` protocol from `Register` and adds `StabilizerRegister` /
  `StabilizerBackend` backed by `stim.TableauSimulator` with automatic qubit-slot recycling,
  full Clifford gate support (including `RX`/`RY`/`RZ` multiples of $\pi/2$), link noise shapes,
  pair aging, and held-qubit memory decay. Scales Clifford DQC (`DQC(ghz(64))`,
  `DQC(graph_state(64))`) to milliseconds and supports 512+ qubits.
- **Multi-hop topologies and routing policy seam:**
  Adds `chain`, `ring`, `grid`, `dumbbell`, and heterogeneous `graph` builders plus
  `shortest_path` and iterative-deepening `all_simple_paths` on `Topology`; adds `NetworkServer`
  ($k$-hop Bell-diagonal entanglement swapping with hub waiting decay and classical swap
  announcement latency); adds optional `route()` and `select()` hooks on `Policy` with built-in
  `shortest_path` (`ShortestPathRouting`), `fidelity_aware` (`FidelityAwareRouting`), and
  `max_matching` (`MaxEdgeDisjointRouting`).
- **Multipartite concurrent tenancy:**
  Generalizes `NetworkServer` and `run_tenants(..., topology=..., placement=...)` to accept
  `{role: node}` mappings for 3-, 4-, and 5-party tenants alongside 2-party tenants, routing
  each request between the physical nodes of its `(src, dst)` roles.
- **Canonical scenario scoring CLI (`qnetbench score` & `qnetbench.scenarios`):**
  Evaluates built-in or external (`module.path:Object`) policies on the five canonical
  multi-tenant scenarios (`deadline_heavy`, `fidelity_heavy`, `verifiers`, `gates`, `switch`);
  also adds `--link-noise` on `qnetbench run` and `scenarios:` in `qnetbench list`.
- **Four new contributed benchmarks (catalog expanded to 72 entries):**
  - `distributed_syndrome`: 2-QPU `[[4,2,2]]` weight-4 boundary stabilizer extraction (DQEC).
  - `mdi_qkd`: 3-party convergent multi-sender `qsend` into an untrusted BSM relay (`charlie`).
  - `quantum_money`: 3-party Wiesner conjugate-coding tokens with explicit `hold_time` storage.
  - `quantum_digital_signatures`: 3-party QDS breaking the classical-coupling ceiling (`5.50 msg/pair`).
- **CI:** Added independent `test-sequence` and `test-stabilizer` jobs to GitHub Actions.
- **Docs:** Switched MkDocs site to the ReadTheDocs (`readthedocs`) sidebar template with MathJax
  support and added a dedicated Concurrent & Multipartite Tenancy guide and `qnetbench.scenarios`
  API reference.

### Changed

- **Vectorized `Register.cnot`, `Register.cz`, and `Register.measure`** using NumPy axis slicing,
  giving 5–7× speedups on 10-qubit statevector benchmarks with bit-for-bit identical traces.

### Fixed

- `bb84` now logs the actual measured bit (`bit`) in `Measurement` events instead of hardcoded `0`
  (with `traces/bb84.jsonl` and `traces/manifest.json` updated).
- Multi-hop `NetworkServer` batch causality for `n >= 2` across concurrent paths, Bell-diagonal
  noise-shape preservation across `SwitchServer` and `NetworkServer`, strict `validate_policy_order`
  across all servers and `contention.simulate`, and bounded path enumeration for large grids.
- Input validation hardening: widened `DQC` classical tally encoding for circuits with `>= 256`
  qubits per node, validated `LinkModel` fields (preventing infinite loops on `NaN` latency),
  rejected non-finite `Engine` delays / `quantum_money` `hold_time` / invalid `pair_age` and
  `coherence_time` / invalid Bell weights, and enforced `n >= 1` in circuit builders.

---

## [1.1.2] — 2026-11-18

The package is unchanged from 1.1.0. Every script in `scripts/paper/` now reproduces its committed data byte for
byte with its documented command. `executed_memory.py` defaults to the 256 draws its committed output used, and two
data files that predated their scripts' current output are regenerated, with no number changed.

---

## [1.1.1] — 2026-11-18

The package is unchanged from 1.1.0. This release adds `scripts/paper/reference_scores.py` and its data, which run
the five scheduling scenarios under the built-in policies and four published schedulers and give the reference
scores a new policy is compared with.

---

## [1.1.0] — 2026-11-18

Contracts are unchanged (API and trace schema 0.3.0), and so is the published corpus: every new
setting defaults to the earlier behaviour, except NetSquid's source timing below.

### Added

- **`LinkModel.noise`, the shape of a link's error at a given fidelity.** `"depolarizing"` (the
  default) is the Werner pair as before. `"dephasing"` puts the whole error on Φ- and `"bit_flip"`
  on Ψ+. The engine prepares the matching Bell-diagonal pair, and holding it mixes it toward I/4 as
  before. The NetSquid supply passes one half of each pair through the matching channel. The
  SeQUeNCe supply makes Werner pairs only and refuses the other shapes.
- `distributed_gate` takes `basis`: `"z"` (default, unchanged) tests computational basis states,
  and `"x"` prepares |±> inputs, on which held-qubit dephasing reaches the utility.
- **Tenants on a star with a switch at its hub** (`run_tenants(..., placement=...)`,
  `qnetbench.backends.reference.switch`). Each tenant's two roles sit on two leaves, every
  leaf has its own link to the hub, and the switch swaps a pair from each leg into the tenant's
  end-to-end pair, so applications are unchanged. In the policy's order, every request whose
  two legs are idle starts at once. The pair that reaches the hub first decays while it waits
  for the other if held qubits decay. The swap composes the legs' Bell-diagonal states, and
  delivery waits one classical delay for the announcement. Without `placement`, runs are
  unchanged.
- `run_once(..., supply_options=...)` passes options to a simulator backend, as `run_tenants` does.
- `qnetbench.apps.util.cfg_choice` for string options with a fixed set of values.

### Changed

- NetSquid's source now draws exponential gaps between pairs by default, as a heralded link with a
  small success probability per attempt does. `timing="fixed"` gives the earlier fixed period.

### Fixed

- The SeQUeNCe supply replayed the same heralding stream for every seed. SeQUeNCe seeds the
  Bell-state-measurement node it creates from the quantum connection's `seed`, which defaulted to 0.
  The supply now gives it a seed per run. Supplies for seed `s` therefore differ from 1.0.0's for
  every `s`.
- The SeQUeNCe supply now also sets each memory's photon encoding to the link fidelity. SeQUeNCe
  builds the stored state from the encoding, which `update_memory_params("raw_fidelity", ...)` does
  not touch. Replay always used the reported fidelity, so this changes no supply. It only keeps
  SeQUeNCe's own state in step with what is replayed.

---

## [1.0.0] — 2026-11-17

The first release on PyPI since 0.1.0: 0.2.0 was prepared but not published, and its changes are
included here. Contracts are unchanged. The published corpus is regenerated on Linux (x86_64, Python 3.12, numpy 2.5.4),
so that CI's Linux job reproduces it byte for byte. Six traces (`chsh`, `clock_sync`, `conference_key`,
`leader_election`, `multihop_qkd`, `qkd`) differ from the earlier macOS corpus in the last digit of some
floats (largest relative difference 2.1e-16), and no event changes.

### Added

- **`qnetbench.tenancy`: several applications running at once on one shared link**, with a
  policy choosing who is served next. `run_tenants` returns one trace per tenant, each valid
  under the ordinary schema. The modelling choices are fields of `ExecutionModel`, and
  `AS_QUEUE_MODEL` sets them the way `qnetbench.contention` assumes. It covers two-role
  applications on one link, and tenants compete for the link only.
- `LinkServer` (`qnetbench.backends.reference.link`), which queues requests and makes pairs.
- Opt-in decoherence of held qubits, dephasing or depolarizing, off by default.
  `Register.settle` applies it on its own random stream, so it moves no other draw.
- `ExecutionModel(service="free_running", storage=n)`: a link that generates regardless of
  demand on the supply's own timeline and holds the newest `n` pairs, so a pair can age before
  it is delivered.
- `run_tenants` maps one link description onto every supply. `attempt_latency` sets the rate
  on SeQUeNCe and NetSquid too, with the new `memo_size` and `frequency` backend settings.
  `supply_options` passes further settings through, such as NetSquid's new random `timing`.
- Policies may define optional `reset` and `on_delivery` methods, for schedulers that keep state
  such as the time since each tenant was last served.
- `PendingRequest.tenant`, `contention.arrival_times`, `Engine.call_at`.
- Experiment scripts in `scripts/paper/`, with their outputs in `scripts/paper/data/`: applications
  executed concurrently, the supplies at one link description, closed-form checks, protocols written
  directly on NetSquid and SeQUeNCe, and published schedulers run on the suite's workloads. Its README
  lists each one.

### Changed

- `run_once` now goes through `LinkServer`, as the one-tenant case. `qnetbench corpus --check`
  confirms its traces are byte-identical.

## [0.2.0] — 2026-11-06

Adds non-scoring roles and regenerated data, and corrects several places where the
tools or documentation said more than the code does.

Contracts move to **0.3.0**: `API_VERSION` and `SCHEMA_VERSION` both add `scores` to
`AppOutcome` and to the `app_outcome` event. It is backward compatible, since it
defaults to true.

### Changed — read this before comparing numbers to 0.1.0

- **`bqc` and `verified_bqc` report a different utility.** A role that cannot judge
  the run, such as the blind-computation server, now sets `scores=False` and is left
  out of the aggregate. Averaging its placeholder in halved the range these
  applications' curves are read from.
- **The published corpus and all paper data were regenerated** under contracts 0.3.0,
  so every trace in `traces/` changed.
- **`qnetbench contention` now runs the replicated experiment.** It used to run a
  single draw of the superseded synchronised model at 12 requests per tenant. It now
  replicates over 32 independent arrival draws at 100 requests per tenant, and takes
  options for the operating point. `default_experiment` is replaced by `replicated_experiment` and
  `render_replicated`.
- **Ties are reported as ties.** `has_inversion` and `render_experiment` use the set of
  policies tied for best, and `best_policy` is removed. An arbitrary maximum reported
  disagreements that were not there.
- **A crashed application role raises `ApplicationFailure`** naming the role and the
  cause. It used to surface as "deadlocked on a rendezvous".
- **Traces are always written with LF line endings**, so checksums hold on Windows.

### Added

- `qnetbench contention` reports the **worst-served application** beside aggregate
  satisfaction, which does not penalize starving one tenant to serve the rest.
- `qnetbench corpus --check` regenerates the corpus and separates byte-identical
  traces from those differing only by float rounding. CI now runs it on Linux, macOS
  and Windows. `compare_traces` is the same comparison as a library call.
- `run_once(demand_override=...)`, and `--min-fidelity`, `--latency-budget`,
  `--staleness-tolerance` and `--priority` on `qnetbench run`, vary a contract without
  editing the application. `app_profile` accepts the same override.
- `--link-fidelity`, `--fidelity-std` and `--attempt-latency` on `qnetbench run`.
- `register_policy`, so a custom policy resolves by name.
- Run and corpus manifests record the Python version, numpy version and platform.
- `scripts/paper/reproducibility.py` measures how far a run reproduces across
  environments, and the sweep scripts are now tracked.
- **`tie_audit`, the first contributed protocol in the catalog** (now 67 entries).
  The core stays at 27 and the published corpus is unchanged: contributed
  protocols are runnable by name and covered by the full-catalog CI test, and
  promoting one is a move into `_CORE` plus a corpus regeneration. TieAudit is a
  verified, entanglement-steered audit of sign consistency: each copy consumes n
  Bell pairs jointly and sends n bits one way, a random affine relabelling plus a
  diagonal-Clifford pad twirls any pair noise into a single attenuation η, and
  hidden test copies give a confidence interval for the audited fraction that
  holds against an untrusted source. It brings a demand pattern the core lacks —
  jointly consumed n-pair bursts whose value decays like F^n, with one-way
  classical traffic and no feed-forward. Reference characterization: F½util
  0.72 ± 0.04, stale½ 0.48 ms, 0.34 messages per pair. It runs on the reference
  and SeQUeNCe backends; NetSquid replays through the same engine.

### Corrected in the documentation

- **Policy modes do nothing in a single-application run.** The documentation said an
  arbiter applied the chosen policy. A single application never has more than one
  pending request per link, so nothing consults the policy, and the trace differs
  only in its header label. Policies take effect in `qnetbench.contention`.
- **The "804 configurations" count is gone**, since it multiplied by arbitration modes
  that do not change a run.
- **"Byte for byte" is now qualified** by what was measured, in the Reproducibility
  section of the Traces guide.

## [0.1.0] — 2026-09-17

First release with the characterization made publication-grade, and the first that
changes published data rather than only adding to it.

Contracts unchanged: `API_VERSION` and `SCHEMA_VERSION` both stay at **0.2.0**.
`qnetbench/api/` and `qnetbench/trace/` are untouched since 0.0.2, and the JSON
Schemas in `docs/specs/` are byte-identical.

### Changed — read this before comparing numbers to 0.0.2

- **The published reference corpus was regenerated.** The backend constructor gave
  link sampling and quantum measurement a *single* RNG stream (and every replay
  backend inherits it), so a backend replaying a pre-generated supply — which draws
  no link samples at all — landed at a different position in that stream than the
  reference backend did, and measurement outcomes stopped being comparable across
  backends at a fixed seed. The two streams are now spawned separately. That
  changed outcomes, and therefore every trace in `traces/` — same schema version,
  different data. Compare `sha256` values in
  `traces/manifest.json` if you have 0.0.2 artifacts to reconcile. Replay is now
  outcome-preserving, which is what makes cross-backend equivalence testable.
- **Characterization crossings are refined by bisection** rather than read off a
  coarse grid, and the default seed count rose from 8 to 32. Reported crossings now
  come with a resolution (the bracket width they were located in) alongside the
  seed spread — on the old grid, a crossing inside the first staleness interval was
  reported as 0.10 ms ± 0.00 when the data only supported "somewhere in (0, 0.2) ms".
  Figures and tables regenerated from 0.0.2 data will differ.
- **Contention tenants replay real arrival patterns.** Each tenant now carries the
  measured inter-arrival shape of its application (normalised to mean 1.0) and an
  independent start phase, instead of issuing on a fixed cadence from `t = 0`.
  Previously, several tenants of one application were one stream counted several
  times — a thundering herd that maximised queueing by construction and left a
  fidelity-ordered policy nothing to order by. The headline operating point moved
  with it: `CAPACITY` 110 → 160 pairs/s. **The ranking inversion still holds**, but
  the utility figures are substantially different.
- `qnetbench.__version__` is single-sourced from the installed distribution
  metadata. It was a hardcoded `"0.0.1"` through the 0.0.2 release, which the
  characterization run manifest recorded — making the stale literal a provenance
  defect, not a cosmetic one.

### Added

- **Run provenance for characterization** (`qnetbench.characterize.provenance`):
  `qnetbench characterize --out DIR` now stamps a `manifest.json` *before* the run
  and finishes it after, so a run that dies half way leaves a directory that says
  so rather than one that looks complete. Records a run id, the app list, seed
  count, the qnetbench version, and the git commit plus dirty flag. `verify_run()`
  raises `RunConsistencyError` on a partial or mixed-run directory. Tables are
  written by the tool rather than by a shell redirect, since `> table.txt`
  truncates at launch.
- **`register_app(app, *, replace=False)`** — adds a benchmark built at runtime to
  the catalog under its own name, so everything name-addressed resolves it
  (`get_app`, `run_once`, `characterize_app`, `catalog_apps()`). This is what lets a
  circuit you loaded or generated reach the harness and the characterizer instead of
  only the low-level backend.
- **Uncertainty and diagnostics on every signature**: per-seed crossing spread,
  bracket width, the utility range across the swept fidelities (`ΔF` — a near-zero
  range is what "fidelity-insensitive" actually means, which a threshold alone
  cannot express), a staleness half-life measured from the curve's own asymptotic
  floor, and the median plus count of per-seed crossings for curves whose mean
  never crosses.
- `qnetbench characterize --latex` emits the cross-application table as a booktabs
  `tabular`, also always written to `--out/table.tex`, so a manuscript `\input{}`s
  the table instead of transcribing it.
- `burstiness_mixes()` — two contention mixes differing in *nothing but arrival
  shape*, isolating the burstiness axis that a fixed-cadence model cannot express.
- `winning_policies()` and `has_inversion()` — several operating points have two or
  three policies tied on exactly the same score, and an argmax silently turns a tie
  into a winner.
- **Documentation site** (`mkdocs.yml`, `docs/`): install and quickstart, a page per
  utility, a tutorial on loading any distributed circuit (built-in families,
  hand-written circuits, Qiskit / MQT Bench imports), and an API reference generated
  from the package docstrings. `pip install "qnetbench[docs]"`, then `mkdocs serve`.

### Fixed

- The replay-backend RNG stream bug described under **Changed** above.
- Stale references in `docs/adopting.md` (`_REGISTRY` → `_CORE`; "all six
  applications" → all 27 core applications).

---

## [0.0.2] — 2026-08-06

The suite as it stood for the first substantive PyPI upload: **27 core protocols, a
66-entry catalog**, three backends, four arbitration modes.

### Added

- Prepare-and-measure protocols and the single-qubit transmission primitive
  (`Host.qsend` / `Host.qrecv`), which moved both contracts to **0.2.0** and added
  the `qubit_sent` trace event: BB84, B92, six-state QKD, oblivious transfer,
  ((3,5)) threshold quantum secret sharing.
- Protocols closing measured gaps in the demand space: heralded teleportation (the
  only super-Poissonian workload), distillation, distil-then-consume gates (mixed
  criticality), position verification (a deadline set by physics), Byzantine
  agreement, leader election, conference key agreement, multi-hop QKD, and others.
- Full-catalog CI coverage — every one of the 66 entries runs noiselessly in CI —
  plus `scripts/plot_curves.py` and the `usage.md` guide.

### Note

`qnetbench.__version__` reported `"0.0.1"` in this release; the distribution
metadata was correct. Fixed in 0.1.0.

---

## [0.0.1]

Name reservation on PyPI.
