# Which evidence still matters after withdrawal?

**CDR research draft.** Two diagnostics address different ways a model could score well for the wrong reason. One tests whether a model can use the number of withdrawn claims as a cue. The other controls whether the same rule function appears under renamed inputs during adaptation. These are private, rule-labeled experiments. The numbers below describe construction and diagnostic programs. No language model or independent human review was used.

## Experiment 1 · Withdrawing a source, its claim or the link between them

An apple is classified as a fruit. Both levels have a report of seeds. Other reports concern a core and sugar. In every model question the names of the subtype and category are hidden. The target and relationship remain visible. Suppose the category report of seeds is withdrawn.

| Subtype report of seeds | Policy | Before removal | After removal | Preserve? |
|---|---|---|---|---|
| Retained | Either source suffices | Yes | Yes | Yes |
| Unavailable | Either source suffices | Yes | Unknown | No |
| Retained | Both sources required | Yes | Unknown | No |
| Unavailable | Both sources required | Unknown | Unknown | Yes |

When both sources are required and one was already absent, the original judgment was open. A second withdrawal leaves it open. The same deletion can thus matter under either policy depending on the remaining evidence. No negative commonsense fact is inferred from silence.

### Data provenance

The [curation recipe](../evaluation/conceptnet_withdrawals.tsv) selects 60 English paths from the pinned ConceptNet 5.7.0 dump. Every path requires five observed assertions. They comprise subtype membership, two claims with a shared relation and target, and one other target at each level. Only a terminal noun marker is merged. The builder preserves 312 original assertions for 300 normalized edges in provenance.json. It rejects absent edges, direct negative counterparts to selected edges and repeated endpoint identifiers within or across paths. The 300 endpoint identifiers also avoid the [previous 14-path pilot](conceptnet_probe.md). This check does not address synonyms, singular and plural forms or prior model exposure.

| Relation | Selected paths |
|---|---:|
| UsedFor | 29 |
| AtLocation | 14 |
| CapableOf | 10 |
| HasProperty | 4 |
| HasA | 3 |

The paths were selected by inspection from exact joins with available alternate targets. They are a convenience sample. Some assertions or taxonomic links may be debatable or polysemous. They require independent sense and suitability review. The protocol treats them as reports in a file. The graph supplies the reports, while CDR supplies withdrawal status, eligibility, policy thresholds and answers.

### Construction

Let S denote an active subtype claim, C the corresponding category claim and L the active membership link. The two eligible routes are S and (C AND L). The first policy accepts either route. The second requires both. Sufficient evidence gives yes, otherwise unknown. A direct comparison asks whether the two decisions match, so its answers are yes and no. The comparison has both states in one prompt. The independent decisions use fresh calls. There is no preceding assistant answer.

Withdraw C, L or S separately. For C and L, vary whether S is available. For S, vary whether L is available while C remains active. Each intervention is crossed with the two policies and two backgrounds. A fourth intervention removes an unrelated report. Report that check separately because its correct comparison is always yes.

In the matched design, compensate for a missing backup by retaining an unrelated claim. The comparison between backgrounds changes two status flags, only one of which is relevant. Within a question exactly one claim is withdrawn. Every comparison has four retained facts before withdrawal and three after. Assertions are shuffled by path. Every opposite-label pair within a policy contains exactly the same multiset of words and punctuation. The audit tokenizes runs of word characters and isolates each non-space punctuation mark. The guarantee is specific to this representation. It does not exclude shortcuts based on position, local phrases or report templates.

| Evaluation unit | Count per rendering | Label counts |
|---|---:|---|
| Unique single decisions | 1,200 | 600 yes, 600 unknown |
| Targeted comparisons | 720 | 360 yes, 360 no |
| Unrelated withdrawal comparisons | 240 | 240 yes |
| Total | 2,160 | 1,200 yes, 360 no, 600 unknown |

The structured and templated English files contain the same 2,160 tasks in different orders. There are 60 underlying paths and one shared logical construction. Do not double the sample size for the two renderings or count every policy as independent. The earlier 14 paths test signed conflict separately. The two benchmarks have different objectives.

### Diagnostic results

A shortcut uses only whether all claims were initially retained and which threshold was printed. It predicts preservation if all claims were retained under the permissive policy or some claim was unavailable under the strict policy. It never reads the query, relationship, changed claim or target. The plain ablation leaves both distractors active in the initial state.

| Diagnostic on the same 720 targeted comparisons | Plain ablation | Matched |
|---|---:|---:|
| Correct from the count shortcut | 720 | 360 |
| Opposite-label pairs with identical token multisets | 0 / 360 | 360 / 360 |
| Maximum correct for a deterministic function of those token counts alone | 720 | 360 |

The last row is an in-sample bound obtained by taking the most frequent label within each identical bag. It is not an estimate of model performance. Both renderings yield the same counts.

**A stronger diagnostic still solves the matched pilot.** The [adversarial audit](../evaluation/reviewer_audit.py) discards the query, relation name and subtype versus category distinction. Within each record it counts retained rows that either lack a target or name a target that occurs twice among the reports. It predicts support at a count of two under the permissive policy and three under the strict policy. This uses local bindings between target strings and statuses, which token counts discard. It gets 2,160 of 2,160 answers and 180 of 180 joint panels correct in each rendering.

The queried target is always the only repeated target. The permissive rule and this shortcut disagree exactly at S=1, C=0, L=0, a state missing from the pilot. In that state the subtype report suffices on its own. The audit constructs pairs that switch the query with evidence fixed or exchange the levels of the two matching reports. Both changes can flip the label while keeping the shortcut input identical. Across the resulting 240 pairs the shortcut gets 240 of 480 answers and zero complete pairs correct. These deliberately selected counterexamples reuse the original paths. Keep them for development and draw new paths for confirmatory evaluation.

A procedure that disregards membership achieves 1,020 / 1,200 individual decisions and 480 / 720 targeted comparisons. It passes 60 / 180 complete intervention panels. A procedure that always accepts either source passes 0 / 180 panels despite 840 correct individual decisions. These diagnostic programs were chosen to expose particular errors.

For each intervention, score all four comparisons, then require those comparisons and their underlying independent decisions to be correct together. Report the latter as joint exact out of 180. Also report how many paths pass all three intervention panels, out of 60. Compare formats by shared question ID, recording both changed predictions and cases correct in both formats. For model comparisons, pair results by path, show wins, losses and ties, and stratify by relation. Shared templates limit inference beyond the selected paths.

### Reproduce and review

From the repository root, use the existing [pinned download](conceptnet_probe.md) and Python environment. Write to new output directories. Use only the messages field as model input. For external model predictions, supply one JSON object with id and prediction per question, as in the [kit guide](study_kit.md). Keep outputs from each format in a separate file.

```bash
.venv/bin/python -m evaluation.withdrawals --design matched --output runs/my-matched
.venv/bin/python -m evaluation.withdrawals --design plain --output runs/my-plain
.venv/bin/python -m evaluation.score_withdrawals runs/my-matched --strategy ignore-link
.venv/bin/python -m evaluation.score_withdrawals runs/my-plain
.venv/bin/python -m evaluation.score_withdrawals runs/my-matched --structured predictions-a.jsonl --prose predictions-b.jsonl
```

The checker reads each English record back into claims and compares it with the structured record. A separate eligibility calculation must reproduce the labels. This checks template fidelity. It does not substitute for independently written questions.

Use copies of review.csv for two independent readers. They should inspect the original meanings in provenance.json. Each reader should answer yes, no or uncertain for the hierarchy, consistency of meaning across levels, distinction of the alternate targets and overall suitability. Require a note for any non-yes rating. Keep the original file unchanged. Review all flagged paths, document resolutions and freeze any revised recipe under a new version before interpreting model scores.

```bash
.venv/bin/python -m evaluation.review_withdrawals runs/my-matched reader-a.csv reader-b.csv
```

[ConceptNet 5](https://conceptnet.io) is available from the Commonsense Computing Initiative under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Preserve the original attribution, edge licenses and transformation history. See the [sharing guidance](https://github.com/commonsense/conceptnet5/wiki/Copying-and-sharing-ConceptNet). No graph data have been published by this experiment.

## Experiment 2 · Can a new domain reuse an old computation?

The [matched pilot](matched_study.md) already separated complete records and their uncertain versions. Its eight evaluation blocks from plants and smartphones contain sixteen context positions. Fourteen use a decision function that also occurs in the adaptation data under renaming or changes in the input truth convention.

The [audit](../evaluation/structure.py) enumerates every assignment to the variables mentioned in a rule. It drops irrelevant axes, groups axes by the output counts in each of their two slices, and enumerates the remaining tied permutations and sign flips. It retains the entire canonical table with fixed yes, no and unknown meanings. It separately checks decision functions and nonconstant pre-priority conflict functions. The comparison intentionally ignores domain feasibility constraints and does not test equivalence of hidden reasoning, subexpressions or the entire language of rules.

| Condition | Train rows | Shared decision functions / 6 | Shared nonconstant conflict functions / 3 |
|---|---:|---:|---:|
| Original screened adaptation | 7,936 | 5 | 2 |
| Size-matched control | 1,125 | 5 | 2 |
| Function holdout | 1,125 | 0 | 0 |

Reject a whole matched training exercise if any covered policy shares a decision function or nonconstant conflict function of the same type with the test set. The size-matched control draws from the original eligible pool without requiring function separation. Match quotas by domain task, question type, answer pattern and mask presence. Both arms contain 387 yes, 387 no and 351 unknown labels. They share 623 screened validation questions and 128 test questions in eight blocks. The 32 optional order probes repeat those comparisons. The two training arms may overlap. Difficulty and the mixture of individual policies may still differ.

The audit found 426 training prompts shared across conditions. Opposition rules appear in 360 of 1,125 holdout prompts and 658 of 1,125 control prompts. The corresponding tie counts are 133 and 209. In each condition, 24 of 26 test uses of a support or opposition expression have an equivalent component function in training when role is ignored. This leaves a substantial difference in conflict exposure alongside whole-function separation.

```bash
.venv/bin/python -m evaluation.structure runs/my-study --output runs/my-structure
.venv/bin/python -m evaluation.score_study --directory runs/my-structure/test --baseline reference
```

To reproduce both adversarial diagnostics after creating the studies above, run the following command with a fresh output directory. The optional source ID adds analyses of the full controlled export and ten further selections from the same pool. The counterexample file contains the reference labels. Keep its metadata and keys out of model prompts.

```bash
.venv/bin/python -m evaluation.reviewer_audit --study runs/my-study --graph runs/my-matched --structure runs/my-structure --source-id my_controlled_source --output runs/my-audit
```

Use strict/train.jsonl or matched/train.jsonl for separate training runs with the same initial model, budget, evaluation code and paired random seeds. Keep validation and test contents fixed. Only use test/questions.jsonl for primary evaluation. The matched pilot supplies the split and its earlier controls, so this is a nested experiment. Report block-level discordance and counts separately for the two test domains. The eight blocks are a small diagnostic. Avoid interpreting a difference between arms as a causal estimate of memorization.

For development, add `--development-domain bird` or another training domain and a fresh output path. The generator removes that domain from training before screening. Report the measured overlap in each audit.json. For example the legal-case development fold already has no decision function overlap before screening. It cannot estimate a benefit of removing such overlap.

## Research context and limits

The split experiment draws on the distinction between familiar pieces and novel combinations in [Keysers et al.](https://arxiv.org/abs/1912.09713). It uses exact truth-table equivalence rather than the distributional metric of that work. The readings in English follow the controlled-language approach to rule reasoning of [Clark et al.](https://arxiv.org/abs/2002.05867). The withdrawal experiment connects evidence preservation to [Park et al.](https://arxiv.org/abs/2611.37980) and the limits of graph coverage for exceptions described by [Allaway et al.](https://aclanthology.org/2023.eacl-main.192/). The rule examples, graph selection and shortcut design were developed iteratively on these pilots. Freeze a new confirmatory sample before asserting gains on independent data.
