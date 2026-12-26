# When does a feature start to matter?

**Research protocol and data card for the CDR matched pilot.** English. Private draft. Controlled source v2. The public v1 snapshot is unchanged.

Two procedures each score 60 out of 80 on direct comparisons. One changes 40 answers when the contexts swap order. The other never changes an answer, yet it reaches the same wrong result by two different routes 20 times. A single comparison score hides the difference. These are deliberately simplified rule solvers. The central empirical question is whether language models exhibit separable errors on the same inputs.

## What another lab can test

A lab can compare an intervention such as a prompt, training method or inference strategy against its own baseline. Each system sees individual records and separate questions asking if two records stay equivalent as more contexts are considered. The evaluation tests whether an improvement in explicit comparisons also appears when equivalence is inferred from individual predictions. It distinguishes overlooking an exception, treating every unknown input as decisive and relying on the first policy alone.

**Primary endpoint.** For one matched block, require both comparison answers and all eight underlying complete decisions to be correct. Report the fraction of the 40 blocks passing this joint test, together with the individual decision, direct comparison and implied comparison scores. A decrease from item accuracy to joint accuracy is expected from compounding errors. Treat that gap alone as inconclusive.

**Falsifiable secondary questions.** Do direct and implied equivalence disagree on the same items? When they agree, are they jointly wrong? Does an irrelevant permutation change the direct response? Does a model leave the answer open when an unobserved feature has no effect? Report cases where a stronger procedure gets worse as well as where it improves. If direct and implied predictions coincide and both procedures are insensitive to order, report that result. These tests make no inference about internal neural representations.

## Relationship to existing work

| Prior work | What it already covers | Specific comparison in CDR |
|---|---|---|
| [BoardgameQA](https://arxiv.org/abs/2306.07934) | Reasoning under contradictory information and preferences | Keep the background fixed for an intervention, then change exactly one background predicate for the matched control |
| [DeReLab](https://aclanthology.org/2026.emnlp-main.1625/) and [support withdrawal](https://arxiv.org/abs/2611.37980) | Updating a conclusion when evidence changes | Elicit independent judgments in fresh conversations to avoid conditioning on the model's previous answer |
| [Contrast Sets](https://aclanthology.org/2020.findings-emnlp.117/), [CheckList](https://aclanthology.org/2020.acl-main.442/) and [CondaQA](https://arxiv.org/abs/2211.00295) | Minimal edits, invariance tests and grouped evaluation | Link two explicit equivalence reports to eight separately elicited decisions and hold the edit constant across a preservation and a separation |
| [Lifted State Hypothesis](https://arxiv.org/abs/2607.19360) | Computation-relative types defined over a context scope | Test the observable equality relation for a stated decision function while expanding that scope |
| [Penguins Don't Fly](https://aclanthology.org/2023.eacl-main.192/) | Instances and exceptions to generics | Reuse the two routes on a small external [ConceptNet probe](conceptnet_probe.md) |

The contribution under investigation is the combined measurement protocol. Claims of novelty, model failure, adaptation benefits and transfer remain open to independent testing.

## Construction and separation

Write D(x,c) for the policy decision on record x in context c. A direct prompt asks whether D(x,c) and D(y,c) agree for every c in a given scope. The implied answer compares the model's independently predicted labels for the same four inputs. It treats unknown as a distinct value. Both routes are scored against the specified function.

1. Start from one [frozen v2 source](controlled_data.md). Each contrast has a pivot feature, a background feature and two contexts. Fix every other value. The four complete records have an identical decision at the initial context. Adding the second context separates the two pivot values under one background and preserves equality under the other. The second context must have both support and opposition rules. In the preservation arm, both decisions may change together.
2. Require all four complete records to be admissible, and remove records already selected for another block. Mask the pivot once per background. Each uncertain record has exactly the two complete records as possible resolutions. The 40 blocks contain 160 distinct complete records and 80 corresponding masks.
3. Per domain, select two blocks with a yes versus no split and two with an open versus committed split. Seeded search prefers both kinds of preservation when feasible. This selection deliberately changes prevalence. The default run has 23 blocks with unchanged control decisions and 17 with both control decisions changing together.
4. Per block, elicit 8 complete decisions, 4 masked decisions, 2 conflict probes on the masks under the second policy and 2 direct comparisons. Match order between control and split questions, shuffle the question file and keep IDs outside the messages. An optional file repeats each comparison with only the order of the contexts or only the record positions reversed. These 160 repetitions do not enlarge the set of 40 blocks.
5. Derive training data separately. Remove every training or validation record resolving to any held-out complete world within its domain. Drop a whole paired exercise if any member overlaps. Exclude universal policy questions because they range over potentially held-out worlds. Restore equal label counts within each retained decision and conflict context. Tests independently expand the masks in the actual chat files and check for overlap.

| Partition | Original v2 | Excluded by world overlap or paired control | Population questions removed | Rebalancing removed | Remaining |
|---|---:|---:|---:|---:|---:|
| Train | 12,591 | 3,486 | 390 | 779 | 7,936 |
| Validation | 1,966 | 495 | 58 | 158 | 1,255 |

The original v2 test export is outside this protocol. The matched set is derived from the original source. Do not add its size to v2 as independent data. The default pilot mixes seven training domains, one validation domain and two domains absent from adaptation. Report the 28, 4 and 8 blocks separately if using adaptation. Within a domain the policies and vocabulary are shared. New domains can reuse logical structures. No structural holdout or pretraining decontamination is claimed.

The [rule-function holdout](paper_experiments.md) derives an additional comparison from this pilot. It removes whole decision and nonconstant conflict functions shared with the two evaluation domains and builds a sample-size control.

### Can one policy suffice?

An exploratory [symbolic baseline](../evaluation/reviewer_audit.py) reads both rule texts. It chooses the policy that mentions the changed feature in more of its two expressions, prefers the presence of opposition on a tie, then breaks remaining ties by display order. It executes only that policy on the two records. This gets 76 of 80 direct comparisons correct, including both comparisons for 36 of 40 blocks. Reversing the views changes six predictions. The analogous score is 514 of 536 on the full v2 test partition's context-scope questions. The two sets share a source.

In 56 of 80 questions the changed feature is absent from one policy, so that policy must give equal decisions on these complete records. The shortcut correctly solves all 56. In the other 24 it gets 20 correct. This limits what a high direct score can show about combining views. The primary joint test also requires individual answers. Future evaluations should include cases where holding either view fixed and changing the other can change the correct comparison.

## Reproduce from a checkout

Use Python 3.10 or newer with the base requirements. The following commands create a new source and study. If a controlled run exists, reuse its explicit source ID and skip the first build. Choose a fresh study directory each time.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
bash releases/v2/shells/prepare_controlled.sh --source-id my_controlled_source --seed 2027
bash releases/v2/shells/prepare_study.sh --source-id my_controlled_source --output runs/my-study --seed 2027
.venv/bin/python runs/my-study/cdr-study/score.py --baseline first-view
.venv/bin/python evaluation/check_controlled.py runs/my-study/adaptation
```

The [researcher instructions](study_kit.md) include a prediction adapter, exact score definitions, diagnostic baselines and optional order checks. The kit runs offline on stock Python. The generator freezes source checksums and writes a separate archive digest. The output stays under the ignored runs directory.

| Output | Use |
|---|---|
| cdr-study.zip | Local scoring kit with user-only messages, separate answer key, linkage file, instructions and scorer |
| blind-review.zip | Answer-free review packet with 40 English items and a blank rating form |
| adaptation/ | Screened train and validation JSONL files with aligned indexes, exclusion list and hashes |
| baselines.json | Reproducible deterministic diagnostics |
| summary.json | Source, seed, sizes and archive digests |

## Pilot results and interpretation

These diagnostics use the default source and selection seed 2027. Each procedure follows the reference program outside its stated simplification. They demonstrate what the measures distinguish. No LLM was evaluated.

| Procedure | Direct correct / 80 | Implied correct / 80 | Both routes wrong and equal / 80 | Joint exact / 40 | Context order changes / 80 |
|---|---:|---:|---:|---:|---:|
| Independent reference replay | 80 | 80 | 0 | 40 | 0 |
| Ignore all opposition | 60 | 60 | 20 | 10 | 0 |
| Compare only in the first context | 60 | 80 | 0 | 20 | 40 |
| Answer yes to every comparison | 40 | 80 | 0 | 0 | 0 |

As a sensitivity check, hold the original v2 source fixed and change the study selection and ordering seed from 0 through 9. Direct scores range from 55–65 of 80 when ignoring opposition and 54–64 of 80 when using the first context. The first procedure changes zero answers under context reversal in each run. The second changes 40 in every run. The exact score tie at seed 2027 need not recur. These are consequences of the diagnostic rules and block construction. Across the 400 block selections, 244 different source comparisons occur, of which 96 occur in multiple runs. The ten runs are correlated. Reproduce with `.venv/bin/python -m evaluation.audit_selection --source-id my_controlled_source`.

The rule that always abstains on a masked decision scores 45 of 160 on those questions despite passing all 40 primary blocks. This exposes a limit of the primary endpoint. Report masked decisions and conflicts alongside it. Conflict labels are imbalanced, with 8 positive cases, 43 negative cases and 29 undetermined cases. A constant answer can appear competitive on this subset.

The [ConceptNet checker](../evaluation/check_conceptnet.py) measures direct and implied judgments on 230 comparisons from 14 hand-selected paths. Under the fixed subtype-first baseline both routes agree on all 230 and are jointly wrong on 79. There are 138 two-context comparisons and 92 one-context comparisons. Repeated graph paths and different prompt formats limit comparisons with the controlled study. Keep the results separate.

## Independent review and research use

Start with the answer-free packet. It covers one decision, one mask, one conflict and one comparison per domain, each drawn from a different block. Ask two independent readers to record a judgment, clarity flag and a comment on ambiguous wording. Withhold the kit and key until both forms are returned. Review participation and external sharing require separate coordination. No review has been collected.

```bash
.venv/bin/python -m evaluation.review_study runs/my-study reader-a.csv reader-b.csv
```

This reports observed agreement, nominal Cohen's kappa where defined, agreement with the key and IDs for adjudication. Resolve every disputed item against the written rule, retain a reason and version any change. The flags start a review and cannot automatically confer verified status. Forty questions are a wording check. Larger studies should include fresh, independently reviewed blocks.

For a paper, fix the primary endpoint, model revisions and prompts before holding out a new confirmatory set. Compare at least two model families and a matched intervention with the same decoding and example budget. Include an independently worded rendering with the same rules as a check on dependence on notation. Compare procedure changes on the same blocks. Report raw counts, paired wins and losses, domain-level results, and sensitivity to omitting each domain. Ten domains and eight held-out-domain blocks offer limited statistical resolution. Report run-to-run variation separately. Do not treat correlated rows or repeated seeds as new independent observations.

## Sharing and maintenance

The first external milestone is a lab reproducing the offline diagnostics from the archive alone and identifying a concrete scoring or wording issue, if any. The next is a small model comparison with an auditable prediction file. Before distributing the pilot publicly, choose explicit terms for the code and constructed data, confirm credits and a contact, freeze a versioned manifest and add a citation pointing to that version. Keep the historical public page unchanged until a separate publication decision. Confirm [ConceptNet attribution and sharing terms](https://github.com/commonsense/conceptnet5/wiki/Copying-and-sharing-ConceptNet) separately for any graph derivatives. The two archives here contain no ConceptNet extracts.

For a contribution, include the kit version and hash, affected question IDs, expected and actual decisions, and a minimal explanation. A proposed new domain should supply feature definitions, admissibility constraints, policies and a worked preserving and separating pair. An independent scorer must reproduce the targets from visible inputs. Report changes to overlap and distribution before accepting a new snapshot. Keep old IDs and artifacts available for reproduction.

Documentation follows [Datasheets for Datasets](https://arxiv.org/abs/1803.09010) and the [dataset card guide](https://huggingface.co/docs/hub/datasets-cards). This study is limited to fictional rule interpretation. It is unsuitable for factual legal, personal, product or safety decisions.
