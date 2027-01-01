# Approved open-source tools and uses for kirimasim-unr

[日本語](OPEN_SOURCE_TOOLS.ja.md) · [README](../README.md) · [AI policy](../AI_POLICY.md)

A missed point is initially undecided. Replay a witness before marking it reachable. For an exclusion, preserve the proof, its assumptions and the review decision.

The table distinguishes minimum requirements (≥), pinned versions and examples of tested configurations. Use each tool only for the purpose shown.

| Tool | Approved use | Conditions and limits | Evidence |
| --- | --- | --- | --- |
| kirimasim | Collect coverage and replay a witness on the original DUT. | Match the target and observation cycle. Preserve the replay record. | [README](../README.md) |
| kirimasim-formal, kirimasim-formal-native | Search for witnesses under the plan’s assumptions. | Record checker, revision and bound. Exhausting the bound leaves reachability undecided. | [README](../README.md) · [Specification (JA)](spec.ja.md) |
| InFormal, AIGER, Certifaiger, Kissat | Generate and independently validate certificates for the proof flow. | Use the pinned tools. Require certificate validation before accepting an unreachable verdict. | [build-proof-tools.sh](../tools/build-proof-tools.sh) · [README](../README.md) |
| Python ≥ 3.12, unittest | Run the checks and validate reports. | Report skipped external checks separately from completed proofs. | [check.sh](../check.sh) |

## Other uses and source access

For an unlisted tool or a different use, [ask the maintainers](https://github.com/kurochan001/kirimasim-unr/issues/new/choose) first. Include the name, version, purpose and proposed evidence. Prior use in CI does not qualify a result as an expected value.

Running a tool grants no permission to inspect or port its source. Keep GPL or LGPL source out of implementation sessions. Follow the [commercial EDA restrictions and approval process](../AI_POLICY.md).
