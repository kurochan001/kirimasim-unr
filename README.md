# kirimasim-unr

We use AI to assist development. People decide specifications and acceptance. [AI policy](AI_POLICY.md)

### Use of commercial simulators and other commercial EDA tools

Commercial software licenses may restrict reverse engineering, use of a product to develop competing products, and publication of comparisons and evaluation results.

To avoid license violations, keep development independent and make verification reproducible, this project prohibits the following activities regardless of the license terms of any individual product.

- Running commercial simulators or other commercial electronic design automation (EDA) tools for the purpose of development, investigation, comparison, or verification within this project
- Comparing behavior, performance or results with those of these products
- Reverse engineering these products or investigating how they work internally
- Asking a third party to perform any of the above activities
- Using or posting output or diagnostics from these products

This prohibition also covers third-party results, anonymized excerpts and summaries. Sharing this material through file attachments or external links is also prohibited.

Base implementation and verification on published standards and specifications, minimal examples you create to reproduce the behavior, analytical solutions, independent reference models and open-source tools approved by the project.

[日本語](README.ja.md)

[Development status](#development-status) · [Coverage support](#coverage-support) · [Running U0 scan](#running-u0-scan) · [Running U1 analyze](#running-u1-analyze) · [Running U2b proofs](#running-u2b-proofs) · [What it decides](#what-it-decides) · [Documents](#documents) · [The kirimasim series](#the-kirimasim-series) · [Specification (Japanese)](docs/spec.ja.md) · [Acceptance tests (Japanese)](docs/acceptance.ja.md) · [FSM walkthrough (Japanese)](docs/example/README.md) · [Example L1 (Japanese)](docs/example-l1/README.md) · [What UNR is (Japanese)](docs/what-is-unr.ja.md) · [Glossary (Japanese)](docs/glossary.ja.md) · [FAQ (Japanese)](docs/faq.ja.md)

[![Specification: 0.2 draft](https://img.shields.io/badge/spec-0.2%20draft-875400)](docs/spec.ja.md)
[![U0 scan: done](https://img.shields.io/badge/U0%20scan-done-40556B)](#running-u0-scan)
[![U1c analyze: done](https://img.shields.io/badge/U1c%20analyze-done-40556B)](#running-u1-analyze)
[![U2b proofs: certificate route](https://img.shields.io/badge/U2b%20proof-certificates-40556B)](#running-u2b-proofs)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-326487?logo=python&logoColor=white)](pyproject.toml)
[![License: Apache-2.0 WITH LLVM-exception](https://img.shields.io/badge/license-Apache--2.0%20WITH%20LLVM--exception-blue)](LICENSE)

kirimasim-unr is a proposed tool that sorts the coverage points a simulation did not hit into three groups: points that a stimulus can reach, points proven unreachable, and points that cannot be decided yet. It aims to tell RTL bugs, missing tests and overly strong assumptions apart.

For each point that was not hit, it will give an input sequence that reaches the point, a proof that no input sequence can, or the reason it cannot decide. Proofs and reviews are kept separate, and a point without enough evidence stays in the coverage denominator. A point found unreachable only becomes a review candidate; the tool never applies an exclusion by itself. [kirimasim simulator](https://github.com/kurochan001/kirimasim) · [Specification (Japanese)](docs/spec.ja.md)

If coverage or formal verification is new to you, start with [What UNR is (Japanese)](docs/what-is-unr.ja.md). To examine your own design, follow the [user guide (Japanese)](docs/user-guide.ja.md); the [list of reason codes (Japanese)](docs/reasons.ja.md) says what each result means and what to do next. The [glossary (Japanese)](docs/glossary.ja.md) explains the terms, and the [FAQ (Japanese)](docs/faq.ja.md) answers common questions.

## Development status

**UNR classifies lines, branches and toggles, and the expressions and FSMs that kirimasim 0.7.1 reports.** Witness search, replay and checked proofs currently work for supported named `cover property` points, and for lines, branches and toggles (of registers updated by the clock) given a target table.

### Coverage support

| Coverage point | Classify hits and misses | Find and replay witnesses | Prove unreachability and check the proof | Stage |
|---|---|---|---|---|
| Named `cover property` | Available | Available | Route A, plus optional scalar induction (route B) | U0–U2c |
| Lines (procedural statements) and branches | Available | Available with a target table (U3b) | Available with a target table (U3c, route A) | U3a–U3c |
| Toggles by bit and direction | Available | Available with a target table (U4a, registers) | Available with a target table (U4a, route A) | U4a |
| Expressions and conditions | Available (`code-3`) | Two-term logical AND or OR | Outcomes verifiable in a binary model | U4b |
| FSM states and transitions | Available (`code-4`) | Initialized internal registers with a plain `case` | Individual states and arcs | U4c |
| Functional bins and crosses | Named bins with explicit instance IDs and thresholds | [Before-edge sampling and replay on the original testbench](docs/example-u5/plan-search.json) | Planned | U5 |

`scan` matches the points selected in the plan. For a functional bin, `MISS` means that the hit count is below `at_least`. For other points, it means the simulation never hit the point. For missed lines, branches and toggles without a target table, `analyze` reports `UNSUPPORTED` (`NO_FORMAL_TARGET`). Lines and branches are searched, and their witnesses replayed on the original DUT, when the plan names a target table, either hand-written or produced by the [optional generator](tools/targets/README.md) (`code_targets`, U3b). With a `proof` section in the plan their unreachability is proved and checked as well (U3c, [base circuit, Japanese](docs/example-u3/README.md)). A proven point becomes `UNREACHABLE` only when the table's counts were matched on two runs or more (`code_target_runs`) and every structure monitor of its target was proven too. Toggles of registers updated only by nonblocking assignments in `always_ff @(posedge <clock>)` work with the same kind of table (U4a, `plan-toggle.json`); inputs, `assign` nets and pulses that return within a time slot are `UNSUPPORTED`. A search that leaves reachability undetermined yields `INCONCLUSIVE`. Neither outcome qualifies for exclusion review.

For the new [expression](docs/example-u4/plan-expression.json) and [FSM](docs/example-u4/plan-fsm.json) plans, use `code_targets` with `kind` and `path`. Set `UNR_TARGETS` to the generator executable to reproduce the table from the DUT before accepting a proof. At least two runs must differ in measured counts for the kind being checked. The original path-only form still selects lines, branches and toggles.

### Roadmap and progress

The [L2 tests](tests/README.md#例題-l2) compare both checkers and witness replay with the exhaustive counter and FIFO models in kirimasim-formal-tests.

UNR reads P12 K1 `sources` and `--coverage-root`. These and the expression and FSM readers were checked on real output of kirimasim 0.7.1 on 2026-12-22. The [development plan](docs/development-priorities.ja.md#コードカバレッジの解析手順) and [acceptance tests](docs/acceptance.ja.md#コードカバレッジの解析試験) describe the steps and completion criteria in Japanese.

| Stage | Scope | Status |
| --- | --- | --- |
| U0 | `scan`: read existing simulation results, then match and classify the named `cover property` points registered in a plan | Done. Tested with fixed inputs built from the run record and on real kirimasim 0.6.1 output |
| U1a–U1d | Search for witnesses with bounded model checking and replay them on the original DUT; compare with the native checker, add a second example, connect to regression | U1a (the fork), U1b (comparing both checkers) and U1c (example L1) done. Tested with fake tools and with real runs of both checkers and kirimasim 0.6.1. U1d (a `formal.json` for regression) is implemented to the form of kirimasim-regress's M8, merged on 2026-12-14 (0ff3547) |
| U2a–U2c | Check unreachability proofs independently and emit review candidates | U2a ([investigation, Japanese](docs/notes/u2a-investigation-2026-12-14.ja.md)) done. U2b implements the certificate route (the upstream shell's certificates checked by the pinned checkers), tested on L0 and L1. Optional scalar induction with native (route B) checks the negated cover or a hand-written invariant. U2c derives and checks candidates for small scalar designs |
| U3a–U3c | Generate targets for lines and branches, replay witnesses on the original DUT and check proofs independently | [Line and branch classification](docs/example/plan-code.json) is available. For U3a, the [base circuit without covers (Japanese)](docs/example-u3/README.md), an example target table with wrong variants, and the table checks (mapping to the measurement, counts from a re-run with monitors) are in place. U3b searches the targets of the plan's table (`code_targets`) and confirms each witness by the point's own count on the original DUT. U3c proves the monitored DUT and checks that each target stands for its point (counts on several runs, proven structure monitors). The optional C++ prototype uses the simulator’s slang pin to generate tables for the base circuit and C01 |
| U4a–U4c | Extend analysis to toggles, expressions and FSMs | The simulator-side development generator 0.3 adds `--expression` and `--fsm` alongside `--toggle`. The [reference circuit and procedure (Japanese)](docs/example-u4/README.md) exercise replay and certificate checks for both new kinds. |
| U5 | Functional coverage and handoff of approved exclusions | [Named bins, crosses and read-only `audit` checks](docs/example-u5/README.md) (Japanese). Only kirimasim-regress applies exclusions |

The start conditions and order of the stages are in [development priorities (Japanese)](docs/development-priorities.ja.md).

## Running U0 scan

Python 3.12 or later is required; there are no dependencies outside the standard library. Messages are in Japanese.

```bash
git clone https://github.com/kurochan001/kirimasim-unr.git
cd kirimasim-unr
./check.sh                       # unit tests (S01–S15) and a scan of the example
```

`scan` reads the result file and coverage file that kirimasim wrote. To scan the example, first run step 1 of the [FSM walkthrough](docs/example/README.md) with kirimasim so that `runs/example` exists, then:

```bash
python3 -m kirimasim_unr scan docs/example/plan.json --out runs/scan-01
```

To install the `kirimasim-unr` command instead, use a virtual environment:

```bash
python3 -m venv .venv
.venv/bin/pip install .
.venv/bin/kirimasim-unr scan docs/example/plan.json --out runs/scan-02
```

`--out` must name a directory that does not exist yet. It receives `points.json`, `report.json`, `review-candidates.json` and, written last, `manifest.json`; an output directory without `manifest.json` is incomplete. Paths in the plan are relative to the plan file.

| Exit code | Meaning |
| --- | --- |
| 0 | Every selected point is HIT or MISS |
| 2 | Input, plan or mapping error, or the output directory already exists |
| 3 | Internal failure |
| 4 | A point had no attempts (NO_ATTEMPT) or is outside U0 (UNSUPPORTED) |
| 130 | Interrupted |

Run kirimasim with `--code-coverage=line,branch` or, on builds with P12 M3, `--code-coverage=line,branch,toggle`. See the [line and branch walkthrough (Japanese)](docs/example/README.md#6-行と分岐を分類するu3-の入口) and [plan-code.json](docs/example/plan-code.json). Select each point by `kind`, full instance path, source position, `ordinal` and `arm`. For a toggle on the least significant bit, use `rise@0` or `fall@0` for `arm`.

If the result includes `files.coverage_sha256`, UNR checks the exact bytes of the coverage file and stops on a mismatch. The report records `simulation.coverage_sha256_verified`. Older results without the digest remain readable. Use `analyze --rerun-baseline` to check for changes in the simulated design.

A positive `count` gives `HIT` and zero gives `MISS`. An unmeasured point is `UNSUPPORTED` (`UNMEASURED`). The `--code-coverage` option changes `design`, so keep separate plans for runs with and without it.

Without `runs/example`, `scan` stops with exit code 2 and names the missing file, and `check.sh` uses the fixed inputs in [tests/fixtures](tests/fixtures/README.md) instead. Setting `KIRIMASIM` to a kirimasim executable (0.7.1 is the version checked now) also runs step 1 and checks it against the run record; see [tests/README.md](tests/README.md).

The [expression and FSM example (Japanese)](docs/example-u4/README.md) separates skipped and masked operands and distinguishes reaching two states from taking a direct transition. Waveforms provide reference counts. Named covers exercise witness replay and proof checking.

## Running U1 analyze

`analyze` does the same matching as `scan`, then searches for a witness of each missed (`MISS`) named `cover property` with checkers. It replays every witness on the unchanged DUT in kirimasim, and calls a point `REACHABLE` only when every sample matches and the cover first holds at the witness's sample. A point without a witness is `INCONCLUSIVE`. No checker starts for points that were already hit.

The plan's `formal.backends` selects the checkers: `informal` is the added CLI of the [kirimasim-formal](https://github.com/kurochan001/kirimasim-formal) fork (U1a), and `native` is [kirimasim-formal-native](https://github.com/kurochan001/kirimasim-formal-native) (U1b). The example's [plan.json](docs/example/plan.json) uses both; [plan-informal.json](docs/example/plan-informal.json) uses the fork alone.

| What | Needed for | How to name it |
| --- | --- | --- |
| kirimasim (0.6.1 or later; 0.7.1 is the version checked now) | Replaying witnesses and the baseline re-run | `--kirimasim` or `KIRIMASIM` |
| The fork's `kirimasim-formal` and `informal`, in the same directory | `informal` | `--informal` or `FORK` |
| `kirimasim-formal-native` | `native` | `--native` or `NATIVE` |

Locally, the pinned fork 2e6dd928 was built with `cargo build --locked --release -p informal-cli`, with `INFORMAL_CADICAL_DIR` pointing at a built CaDiCaL; the native checker was built with the macOS route of its README (source 78069b3; `src` is unchanged up to 71b5a55).

```bash
export KIRIMASIM=/path/to/kirimasim
export FORK=/path/to/kirimasim-formal/target/release/kirimasim-formal
export NATIVE=/path/to/kirimasim-formal-native/build/kirimasim-formal-native
python3 -m kirimasim_unr analyze docs/example/plan.json --out runs/analyze-01
```

For a native build with `--details`, add `"native_budget": {"query_timeout_ms": 500, "total_timeout_s": 10}` under `formal`. An empty object requests the defaults of 3000 ms per query and no total limit. Omit the field for the original four-argument interface. The report records each property's `reason` and `checked_samples`. A partial search preserves earlier witnesses. `formal.timeout_s` still limits the entire process.

Native bounded witnesses can include individual memory words such as `mem[0]` in the top module. The replay bench observes each word through a read-only wire. It preserves the DUT's initial values and reports `INCONCLUSIVE` when the witness depends on an arbitrary initial word.

With a native build supporting `--antecedents`, set `"native_antecedents": true` under `formal` to check whether assertion triggers can occur. `report.json` lists them under `analysis.backends.native.antecedents`. `sample` is the trigger and `completion_sample` is the last observation of the consequent. An earlier term can already fail when the full sequence extends beyond the bound. The diagnostic pass shares the time budget. A trigger missed within the bound supplies no proof and has no effect on review candidates.

Before any checker starts, `inspect` of the replay kirimasim (P8 M1, 7576f3bf and later) checks that `simulation.instance` is an instance of `formal.top`, that `formal.clock` and `formal.inputs` match the DUT's input ports by name and width. If not, the command exits with code 2 and writes nothing. It also checks that every instance inside the DUT, and every parameter value, is the same as when the DUT is elaborated alone; if not (a testbench `defparam`, for example), the unhit points are `UNSUPPORTED`. The queries are kept in `evidence/inspect/`. With a kirimasim that has no `inspect`, the check is skipped.

With `--rerun-baseline`, the original simulation runs again with its recorded arguments and seed, and the analysis starts only if the design and the coverage match; otherwise the command exits with code 2 and writes nothing. For the example at depth 3, `state_10` is `REACHABLE` at sample 2 with both witnesses, and `state_11` is `INCONCLUSIVE` (the native checker searched to depth 3 without a hit; the fork is undecided), so the exit code is 4.

Circuits with multi-bit inputs and state and an initial reset assumption work with the fork and vector-capable native builds (U1c). UNR checks every native trace sample against the `signals` table before replaying the raw bits. In a circuit with a reset, the registers are X at sample 0 of the replay; if every later value and the reach time match the witness, the point is still `REACHABLE`, and the signals that were X are recorded in the evidence. [Example L1](docs/example-l1/README.md) runs the two circuits of the handbook.

The answers of the two checkers are combined per point. A witness that replays makes the point `REACHABLE`. If the other checker finished the search at the same depth and reported no hit, the point is `DISAGREEMENT` (exit code 3). A timeout or broken output of the other checker does not change the verdict; it is listed in `notices` and raises the exit code. Contradicting assumptions (`INCONSISTENT`) from either checker come first; if the other checker failed, that is listed in `notices` and the exit code is 3.

Besides the four JSON files of `scan`, the output directory keeps the evidence under `evidence/`: one checker run in `evidence/<search_key>/` (everything the checker wrote, its standard output and error, and `invocation.json`), the checks of one point by one checker in `evidence/<run_key>/<checker>/` (`check.json` and, for each replay, the DUT, testbench, result, coverage and waveform), the baseline re-run in `evidence/baseline/`, and the `kirimasim inspect` queries in `evidence/inspect/`. `manifest.json` holds the hash of every file. The evidence includes waveforms and logs: do not commit it.

| Exit code | Meaning for `analyze` |
| --- | --- |
| 0 | Every selected point is hit, `REACHABLE` or `UNREACHABLE`, and no checker had a problem |
| 2 | Plan, input or mapping error (including an input missing from `formal.inputs`), a missing checker executable, contradicting assumptions (`INCONSISTENT`), a baseline mismatch, or the output directory already exists |
| 3 | Checker failure or broken report, a witness that fails the structural check, the replay or the reach-time check (`ERROR`), or the checkers disagree (`DISAGREEMENT`) |
| 4 | `INCONCLUSIVE`, `UNSUPPORTED`, no attempts, or a timed-out point or checker remains |
| 130 | Interrupted |

With `--regress-out DIR`, the output also gets a `formal.json` (`kirimasim-regress.formal/1`) for the runner tests of [kirimasim-regress](https://github.com/kurochan001/kirimasim-regress) (M8, U1d). `DIR` is the regression attempt's `out/`, and the output directory goes under it. There is one `cover` check per planned target: `REACHABLE` is `reached` with the replay's waveform, a miss that the native checker searched to the full depth is `unreached` with the depth, a timeout is `timeout`, errors and disagreements are `error`, and everything else is `unknown`. Proof results and review candidates are left out, because the regression's form has no state for a proven unreachable cover. In the regression plan, write for example `formal = { manifest = "unr/formal.json", rules = [{ check = "state_11", expect = ["unreached"], min_depth = 3 }] }`.

```bash
python3 -m kirimasim_unr analyze docs/example/plan.json --out "$ATTEMPT_OUT/unr" --regress-out "$ATTEMPT_OUT"
```

The verdicts and reasons are in the [list of reason codes (Japanese)](docs/reasons.ja.md), and the choices the implementation made within the specification in [HANDOFF.md (Japanese)](HANDOFF.md#u1-の実装記録2026年12月14日). [tests/README.md (Japanese)](tests/README.md) describes the tests that run without a checker.

## Running U2b proofs

With a `proof` section in the plan, `analyze` follows the U1 search by having the upstream shell bundled with the fork (`informal shell --certificate`) prove every cover of the DUT. A point the shell calls unreachable becomes `UNREACHABLE` only when its certificate passes checkers that share no code with InFormal ([Certifaiger](https://github.com/Froleyks/certifaiger), the [AIGER tools](https://github.com/arminbiere/aiger) and the SAT solver [Kissat](https://github.com/arminbiere/kissat)); the shell's own answer is never enough. The checkers confirm the bit-level model that InFormal built from the SystemVerilog, so the elaboration and the bit-blasting stay trusted; each candidate says so in `checked_scope`.

```bash
tools/build-proof-tools.sh ../proof-tools   # fetch and build the pinned checkers (once)
export PROOF_TOOLS=$PWD/../proof-tools
python3 -m kirimasim_unr analyze docs/example/plan-proof.json --out runs/proof-01 --rerun-baseline
```

With a native build that supports `--induct`, [plan-induction.json](docs/example/plan-induction.json) requests both routes. Route B checks initialization, closure under a transition and exclusion of the target on a separately elaborated scalar design. Supply an invariant per plan target ID in `proof.invariants`, or omit it to check the negation of the cover. A failed or incomplete check leaves the point out of review. A satisfying assignment in the induction step can start in an unreachable state.

```bash
python3 -m kirimasim_unr analyze docs/example/plan-induction.json --out runs/induction-01 --rerun-baseline
```

Set `"import_invariants": true` in `proof` to derive a candidate from the checked certificate for each target without a hand-written invariant. This supports small scalar designs with up to ten input and state bits relevant to the expression. If derivation fails the result stays inconclusive. Each point's `induction` record includes the origin and the results of the checks.

[tools/build-proof-tools.sh](tools/build-proof-tools.sh) fetches the versions pinned in the fork's [third-party.md](https://github.com/kurochan001/kirimasim-formal/blob/2e6dd928f2a91f3792948bd2de36adc9cdc6eb3f/docs/third-party.md) (AIGER 039ec1a, Certifaiger b540f0c, Kissat 8af8e56, all MIT-licensed) from GitHub and builds them in a directory that must not exist yet. It needs git, make, a C compiler and a C++23 compiler, and works around the two problems that stop the fork's one-line recipe on macOS ([U2a record, Japanese](docs/notes/u2a-investigation-2026-12-14.ja.md#環境と版)). Nothing is added to this repository. `analyze` records the checkers' hashes in `manifest.json` and in the keys.

In `formal`, the plan gives each assumption a role (`assumption_roles`: `reset` or `environment`) and lists the covers of required behaviour (`required`). With any assumption, whatever its role, `required` must list at least one cover. Every required cover and every cover the simulation hit must also be reached under the assumptions; if a required cover is unreachable, the assumptions are too strong and the proofs become `INCONSISTENT` (`OVERCONSTRAINED`). For `environment` assumptions, the results of a run without them are shown next to each point. When the DUT has parameters (`parameter` or `#(`), the plan declares with `parameter_overrides: {}` that the simulation instance overrides none.

In example L0, `state_11` (`cp_11`) becomes `UNREACHABLE` with one review candidate (exit 0). In [example L1 (Japanese)](docs/example-l1/README.md), the two `default` items and `gu-guard` that the handbook calls unreachable, and `gu-test` under the functional-mode contract, become `UNREACHABLE`; the handbook's overconstraining assumption gives `OVERCONSTRAINED`.

Review candidates (`review-candidates.json`) come only from runs with the baseline rerun (`--rerun-baseline`) and without errors or disagreements. Points where the two-valued proof may miss what the four-valued simulation does (an X or Z literal or an undriven signal in the model, states without an initial value and no reset assumption, or a combinational loop or a process that is not re-evaluated in the DUT, for example) are not candidates either. Each candidate shows the proof's invariant over RTL names (`invariant`), and UNR checks that invariant at every clock of the baseline rerun and of the witness replays (`simulation_check`); a state that breaks it means InFormal's model and kirimasim read the DUT differently, and the point becomes `DISAGREEMENT` (`INVARIANT_AGAINST_SIMULATION`). Each carries the hashes of its evidence, the assumptions and scope, and a draft of the regression exclusion row; a person decides in review whether to exclude. UNR applies no exclusion. The reasons for withholding a candidate are in the [list of reason codes (Japanese)](docs/reasons.ja.md#候補にしない理由).

## What it decides

In the example, a state machine steps through `00 → 01 → 10 → 00`. With the input held, neither `10` nor `11` is reached. With the input driven, `10` is reached. Concluding that `11` is unreachable needs separate evidence that no input sequence reaches it.

| Missed point | What existing tools showed | Next step UNR points to |
| --- | --- | --- |
| `cp_10` | Not reached at depth 2. At depth 3 both checkers reach it at sample 2, and the simulation hit it once with `+drive`. | Replay the witness on the original DUT and add it to the tests. |
| `cp_11` | Not reached by either checker even at depth 20. IC3 on the upstream InFormal shell returned `unreachable`, and independent checkers confirmed its certificate (the invariant `!(hi && lo)`). | Undecided in U1. U2b calls it `UNREACHABLE` and writes a review candidate; a person reviews whether the specification also means the design never to reach it. |

This example proves that the named cover `cp_11` for state `11` is unreachable. The [FSM example (Japanese)](docs/example-u4/README.md) analyzes the simulator’s state and transition counters directly.

The [`local-coverage-unreachable` example in lsi-verification-handbook](https://github.com/kurochan001/lsi-verification-handbook/tree/7293e382044ef74973b57f02519b1575e7a05e9e/examples/local-coverage-unreachable) does the same classification with SBY and Verilator. UNR follows its classification vocabulary and uses its circuit as the second example. Approved exclusions are applied by [kirimasim-regress](https://github.com/kurochan001/kirimasim-regress).

### Covered / Uncovered / UNR / undetermined

Coverage tools and guides often sort points into four states: **Covered**, **Uncovered**, **UNR (Unreachable)** and **undetermined**. Points that a person takes out of the totals (**Excluded** or **Ignored**) and points that are never measured (**Disabled**) are kept apart (see, for example, [this article, in Japanese](https://qiita.com/sukimaengineer/items/eb84a78683a8d1605ed5)). The names and the details differ from tool to tool. In UNR's terms:

![Covered / Uncovered / UNR / undetermined and UNR's verdicts. A point that kirimasim's simulation passed at least once is a hit (HIT) and is Covered. UNR's analyze sorts the missed points (MISS): a point whose witness replays on the original design is REACHABLE (Uncovered), a point with an independently checked certificate is UNREACHABLE (UNR, Unreachable), and a point that is neither is INCONCLUSIVE or similar (undetermined). All four stay in the coverage denominator. People review UNREACHABLE points: if the specification rules the point out too, they exclude it with the reason, evidence and approver in the kirimasim-regress plan (Excluded, the only points that leave the denominator); otherwise it is an RTL bug to fix. Points never measured (Disabled) are MAPPING_ERROR (NOT_FOUND) or UNSUPPORTED (UNMEASURED).](docs/diagrams/coverage-states.svg)

| Common state | Meaning | In UNR |
| --- | --- | --- |
| Covered | Passed in the tests | `HIT` in `scan`. `analyze` does not search it (`NOT_RUN`, `ALREADY_HIT`). |
| Uncovered | Reachable, but not passed in the tests | A missed point (`MISS`) whose witness replays on the original DUT: `REACHABLE`. The witness is material for a new test. |
| UNR (Unreachable) | No input sequence passes it | `UNREACHABLE`, only with a certificate checked by independent checkers (for line, branch and toggle points, also with the proven target tied to the measured point). It is handed to people as a review candidate; UNR does not take it out of the totals. |
| undetermined | Not yet any of the above | `INCONCLUSIVE` (nothing found within the depth, a timeout, a certificate that could not be checked, a target not tied to its point, and so on). `NOT_RUN` (`NO_ATTEMPT`), `UNSUPPORTED`, `MAPPING_ERROR`, `ERROR`, `DISAGREEMENT` and `INCONSISTENT` also fall here, since they decide nothing about reachability. Each comes with a reason that points to the next step: a deeper search, a longer time limit, other assumptions, a corrected target table or measurement settings. |
| Excluded / Ignored | Taken out of the totals by a person | UNR never excludes. A person reviews the candidate and, to exclude it, writes the reason, the evidence and the approver in the kirimasim-regress plan. The candidate's `exclude_draft` is the draft. |
| Disabled | Never measured | Points of a kind not selected with kirimasim's `--code-coverage` are missing from the coverage, so they cannot be matched: `MAPPING_ERROR` (`NOT_FOUND`). Points that kirimasim does not count (`unmeasured`, such as declaration initializers) are `UNSUPPORTED` (`UNMEASURED`), with kirimasim's reason. |

UNR differs from common use in four ways:

- **A simulation alone never makes a point Uncovered.** In a simulation report, "uncovered" usually says only that the point was not passed. UNR calls that a miss (`MISS`). A miss stays on the undetermined side until a replayed witness shows that it is reachable or a checked proof shows that it is not.
- **UNR (Unreachable) is not excluded right away.** Tools that decide unreachability automatically also ask the designers to confirm it, since the tool can be wrong. UNR checks the certificate with separate checkers and looks for four-valued behaviour the two-valued proof may miss and for assumptions that are too strong, and still leaves the decision to people. Even a correct proof can reveal an RTL bug, if the specification says the point should happen.
- **undetermined points are not moved into another state to bring their count to zero.** They keep their reasons.
- **The denominator does not change.** Covered, Uncovered, UNR (Unreachable) and undetermined points all stay in the coverage denominator. Only points that a person excludes leave it.

In this classification, "UNR" names a state of a point. The name of this repository, UNR (unreachability), is the analysis that sorts the missed points; `UNREACHABLE` is one of its answers. The [beginner's explainer (Japanese)](docs/what-is-unr.ja.md#covered--uncovered--unr--undetermined-との対応) has the same table.

## Documents

The design documents are in Japanese for now.

| Document | Contents |
| --- | --- |
| [What UNR is, for beginners](docs/what-is-unr.ja.md) | Why points are missed, the three answers UNR gives, how they map to Covered / Uncovered / UNR / undetermined, the overall flow, what UNR does not do, what works today |
| [User guide](docs/user-guide.ja.md) | How to examine the missed points of your own design: a counter as the example, the plan fields, how the answer changes with the conditions, reviewing candidates |
| [Reason codes](docs/reasons.ja.md) | The meaning, verdict, exit code and next step of every reason in `report.json` |
| [Lines, branches and toggles](docs/code-coverage.ja.md) | Target tables and monitors, when a target's proof counts for its point, behaviour a proof misses, supported range |
| [Internals](docs/architecture.ja.md) | Modules, order of work, replay timing, evidence files, what is trusted |
| [Glossary](docs/glossary.ja.md) | Terms of coverage, formal verification, UNR's inputs and outputs, scan classes, verdicts, exit codes and related tools |
| [FAQ](docs/faq.ja.md) | How verdicts are decided, how to read scan's exit codes and warnings, exclusions and day-to-day use |
| [Z3 explained](docs/z3.ja.md) | The answers of the SMT solver Z3 (`sat`, `unsat`, `unknown`), where the series uses it, how it serves bounded checks and proofs, and why UNR does not take its answers as given |
| [Why UNR comes first, and the implementation order](docs/development-priorities.ja.md) | Order and start conditions of each stage, the ladder of examples, requests to other repositories, decision points, open decisions |
| [Development handoff](HANDOFF.md) | Starting point for Claude Code, scope of the first implementation, completion criteria |
| [Requirements and behavior specification](docs/spec.ja.md) | Inputs, matching, reachability verdicts, proofs, reviews, plan for each stage |
| [Acceptance tests](docs/acceptance.ja.md) | Normal cases, tests that guard against wrong exclusions, disagreement between the checkers |
| [FSM walkthrough](docs/example/README.md) | Simulation, two bounded checks, a reference IC3 run on the upstream shell |
| [Example verification plan](docs/example/plan.json) | JSON that makes the planned input contract concrete |
| [Example L1](docs/example-l1/README.md) | U1c on the two circuits of the handbook (reset, multi-bit, a reach at depth 15): steps, results and the issues found |
| [U2a investigation record](docs/notes/u2a-investigation-2026-12-14.ja.md) | The upstream shell's certificates, the pinned checkers, mapping invariants back to RTL names, the plan fields and the U2b design proposal |
| [Plan review record](docs/notes/plan-review-2026-12-13.ja.md) | What was confirmed against the pinned sources and by measurement, problems found, changes made in specification 0.2, open points |

## The kirimasim series

This repository is developed as part of the kirimasim series. The diagram is based on the one in [kirimasim's README](https://github.com/kurochan001/kirimasim/blob/main/README.md#related-repositories). After U0, UNR joined the repositories managed by [kirima-meta](https://github.com/kurochan001/kirima-meta) in [kirima-meta#6](https://github.com/kurochan001/kirima-meta/pull/6), and the suite baseline [`2026.12.1`](https://github.com/kurochan001/kirima-meta/blob/b0da79695d9199122cf5a9d8840fe8ccd28cb1c6/manifest.lock.json) records it. The two checkers and their shared tests joined in [kirima-meta#9](https://github.com/kurochan001/kirima-meta/pull/9). The teal outline marks that scope.

![kirimasim-unr in the kirimasim series. kirima-meta manages 17 repositories, including the kurochan001 fork of slang; upstream slang is outside this group. kirimasim-unr reads the result and coverage files that kirimasim writes. kirimasim-regress and kirimasim-bench run kirimasim, and kirimasim uses slang and runs conformance tests and RTL examples. kirimasim-ams connects kirimasim to kirimaspice, and integration with kirimasim-fmi is planned. kirimasim-unr asks kirimasim-formal and kirimasim-formal-native for witnesses and proofs.](docs/diagrams/related-repositories.svg)

### Where UNR fits

kirimasim-unr works after simulation and before coverage sign-off. kirimasim-regress runs a verification plan and reports how much coverage was hit; UNR takes the points that were still missed and finds out why. It does not simulate, it does not prove anything itself, and it never applies an exclusion.

1. **Read (U0, available now).** UNR reads the result file and coverage file that kirimasim wrote, checks that the run is usable as evidence, and matches the points named in a plan. This is the arrow from kirimasim-unr to kirimasim in the diagram.
2. **Search and replay (U1; U1a–U1c are available now).** For each missed named cover, UNR asks the checkers kirimasim-formal and kirimasim-formal-native for an input sequence that reaches it, and replays that sequence on the original design in kirimasim's four-state simulation. A point that replays is a missing test. These are the arrows to the two checkers in the bottom row of the diagram.
3. **Prove and review (U2; the U2b certificate route is implemented).** A point is called unreachable only when a proof is checked independently of the checker that produced it. Such points become review candidates. A person decides whether to exclude each one and writes the exclusion into the kirimasim-regress plan; UNR does not edit the coverage or the plan.

So UNR sits between the simulator and the checkers, and it hands its conclusions to people rather than to the coverage database.

| Repository | Relation to UNR |
| --- | --- |
| [kirimasim](https://github.com/kurochan001/kirimasim) | The SystemVerilog simulator. UNR reads its result file (`--result`) and coverage file (`--coverage`), and replays witnesses in four-state simulation |
| [kirimasim-formal](https://github.com/kurochan001/kirimasim-formal) | A fork of InFormal. Its added CLI runs bounded model checking and writes witnesses as VCD. Used from U1a. In U2b its bundled upstream shell writes the certificates |
| [kirimasim-formal-native](https://github.com/kurochan001/kirimasim-formal-native) | A separate checker built on slang and Z3. Compared with kirimasim-formal in U1b |
| [kirimasim-formal-tests](https://github.com/kurochan001/kirimasim-formal-tests) | The shared specification and tests for the two checkers. UNR follows its result contract and its checking and replay steps |
| [kirimasim-regress](https://github.com/kurochan001/kirimasim-regress) | The regression tool. It applies approved exclusions; UNR never rewrites the original coverage |
| [lsi-verification-handbook](https://github.com/kurochan001/lsi-verification-handbook) | A guide to LSI verification. UNR follows the vocabulary of its `local-coverage-unreachable` example and uses that circuit as its second example |

## License

kirimasim-unr is licensed under the Apache License 2.0 with LLVM Exceptions (`Apache-2.0 WITH LLVM-exception`), the same license as kirimasim. See the [canonical LICENSE](LICENSE) and the [Japanese reference translation](LICENSE.ja.md). Files without a separate notice are under this license.
