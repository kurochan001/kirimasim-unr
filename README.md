# kirimasim-unr

[日本語](README.ja.md)

[Development status](#development-status) · [Running U0 scan](#running-u0-scan) · [What it decides](#what-it-decides) · [Documents](#documents) · [The kirimasim series](#the-kirimasim-series) · [Specification (Japanese)](docs/spec.ja.md) · [Acceptance tests (Japanese)](docs/acceptance.ja.md) · [FSM walkthrough (Japanese)](docs/example/README.md)

[![Specification: 0.2 draft](https://img.shields.io/badge/spec-0.2%20draft-875400)](docs/spec.ja.md)
[![U0 scan: implemented](https://img.shields.io/badge/U0%20scan-implemented-40556B)](#running-u0-scan)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-326487?logo=python&logoColor=white)](pyproject.toml)
[![License: Apache-2.0 WITH LLVM-exception](https://img.shields.io/badge/license-Apache--2.0%20WITH%20LLVM--exception-blue)](LICENSE)

kirimasim-unr is a proposed tool that sorts the coverage points a simulation did not hit into three groups: points that a stimulus can reach, points proven unreachable, and points that cannot be decided yet. It aims to tell RTL bugs, missing tests and overly strong assumptions apart.

For each point that was not hit, it will give an input sequence that reaches the point, a proof that no input sequence can, or the reason it cannot decide. Proofs and reviews are kept separate, and a point without enough evidence stays in the coverage denominator. A point found unreachable only becomes a review candidate; the tool never applies an exclusion by itself. [kirimasim simulator](https://github.com/kurochan001/kirimasim) · [Specification (Japanese)](docs/spec.ja.md)

## Development status

The repository holds draft specification 0.2, a small example that runs with existing tools, and the U0 `scan` command. `scan` only reads simulation results and classifies the planned points: it starts no checker, and it always writes zero review candidates. `analyze` is accepted but not implemented, and never returns success. Nothing here changes coverage exclusions. The plan was reviewed on 2026-12-13; the review split the stages, added examples and listed requests to other repositories. [Plan review record (Japanese)](docs/notes/plan-review-2026-12-13.ja.md)

| Stage | Scope | Status |
| --- | --- | --- |
| U0 | `scan`: read existing simulation results, then match and classify the named `cover property` points registered in a plan | Implemented. Tested with fixed inputs built from the run record; not yet run on real kirimasim 0.6.1 output |
| U1a–U1d | Search for witnesses with bounded model checking and replay them on the original DUT; compare with the native checker, add a second example, connect to regression | Next (U1a) |
| U2a–U2c | Check unreachability proofs independently and emit review candidates | Not started |
| U3–U5 | Code coverage such as statements, branches, toggles and FSMs; functional coverage; handing approved exclusions over | Not started |

The start conditions and order of the stages are in [development priorities (Japanese)](docs/development-priorities.ja.md).

## Running U0 scan

Python 3.12 or later is required; there are no dependencies outside the standard library. Messages are in Japanese.

```bash
git clone https://github.com/kurochan001/kirimasim-unr.git
cd kirimasim-unr
./check.sh                       # unit tests (S01–S15) and a scan of the example
```

`scan` reads the result file and coverage file that kirimasim wrote. To scan the example, first run step 1 of the [FSM walkthrough](docs/example/README.md) with kirimasim 0.6.1 so that `runs/example` exists, then:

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
| 3 | Internal failure, or `analyze` (not implemented) |
| 4 | A point had no attempts (NO_ATTEMPT) or is outside U0 (UNSUPPORTED) |
| 130 | Interrupted |

Without `runs/example`, `scan` stops with exit code 2 and names the missing file, and `check.sh` uses the fixed inputs in [tests/fixtures](tests/fixtures/README.md) instead. Setting `KIRIMASIM` to a kirimasim 0.6.1 executable also runs step 1 and checks it against the run record; see [tests/README.md](tests/README.md).

## What it decides

In the example, a state machine steps through `00 → 01 → 10 → 00`. With the input held, neither `10` nor `11` is reached. With the input driven, `10` is reached. Concluding that `11` is unreachable needs separate evidence that no input sequence reaches it.

| Missed point | What existing tools showed | Next step UNR points to |
| --- | --- | --- |
| `cp_10` | Not reached at depth 2. At depth 3 both checkers reach it at sample 2, and the simulation hit it once with `+drive`. | Replay the witness on the original DUT and add it to the tests. |
| `cp_11` | Not reached by either checker even at depth 20. IC3 on the upstream InFormal shell returned `unreachable`. | Leave it undecided in U1. In U2, check the initial values and the invariant, and review whether the specification also means the design never to reach it. |

UNR starts with the named `cover property` points that kirimasim already writes. Code coverage such as statements, branches, toggles and FSMs comes after the meaning of each measurement point and the simulator's output contract are confirmed. Unreachable points are written out as review candidates, and the original coverage is kept.

The [`local-coverage-unreachable` example in lsi-verification-handbook](https://github.com/kurochan001/lsi-verification-handbook/tree/7293e382044ef74973b57f02519b1575e7a05e9e/examples/local-coverage-unreachable) does the same classification with SBY and Verilator. UNR follows its classification vocabulary and uses its circuit as the second example. Approved exclusions are applied by [kirimasim-regress](https://github.com/kurochan001/kirimasim-regress).

## Documents

The design documents are in Japanese for now.

| Document | Contents |
| --- | --- |
| [Why UNR comes first, and the implementation order](docs/development-priorities.ja.md) | Order and start conditions of each stage, the ladder of examples, requests to other repositories, decision points, open decisions |
| [Development handoff](HANDOFF.md) | Starting point for Claude Code, scope of the first implementation, completion criteria |
| [Requirements and behavior specification](docs/spec.ja.md) | Inputs, matching, reachability verdicts, proofs, reviews, plan for each stage |
| [Acceptance tests](docs/acceptance.ja.md) | Normal cases, tests that guard against wrong exclusions, disagreement between the checkers |
| [FSM walkthrough](docs/example/README.md) | Simulation, two bounded checks, a reference IC3 run on the upstream shell |
| [Example verification plan](docs/example/plan.json) | JSON that makes the planned input contract concrete |
| [Plan review record](docs/notes/plan-review-2026-12-13.ja.md) | What was confirmed against the pinned sources and by measurement, problems found, changes made in specification 0.2, open points |

## The kirimasim series

This repository is developed as part of the kirimasim series. How the repositories relate is described in [kirimasim's README](https://github.com/kurochan001/kirimasim/blob/main/README.md#related-repositories). The repository will be added to the series table in [kirima-meta](https://github.com/kurochan001/kirima-meta) after U0 is complete.

| Repository | Relation to UNR |
| --- | --- |
| [kirimasim](https://github.com/kurochan001/kirimasim) | The SystemVerilog simulator. UNR reads its result file (`--result`) and coverage file (`--coverage`), and replays witnesses in four-state simulation |
| [kirimasim-formal](https://github.com/kurochan001/kirimasim-formal) | A fork of InFormal. Its added CLI runs bounded model checking and writes witnesses as VCD. Used from U1a |
| [kirimasim-formal-native](https://github.com/kurochan001/kirimasim-formal-native) | A separate checker built on slang and Z3. Compared with kirimasim-formal in U1b |
| [kirimasim-formal-tests](https://github.com/kurochan001/kirimasim-formal-tests) | The shared specification and tests for the two checkers. UNR follows its result contract and its checking and replay steps |
| [kirimasim-regress](https://github.com/kurochan001/kirimasim-regress) | The regression tool. It applies approved exclusions; UNR never rewrites the original coverage |
| [lsi-verification-handbook](https://github.com/kurochan001/lsi-verification-handbook) | A guide to LSI verification. UNR follows the vocabulary of its `local-coverage-unreachable` example and uses that circuit as its second example |

## License

kirimasim-unr is licensed under the Apache License 2.0 with LLVM Exceptions (`Apache-2.0 WITH LLVM-exception`), the same license as kirimasim. See the [canonical LICENSE](LICENSE) and the [Japanese reference translation](LICENSE.ja.md). Files without a separate notice are under this license.
