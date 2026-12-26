# CDR research notes · 25 December 2026

**Working target · ICML 2027, Datasets, Evaluations and Benchmarks**

**Status · Development pilots.** The public v1 snapshot is unchanged. The current pilots informed the design of the diagnostics. Reserve new rule families, graph paths and wording for confirmation. No independent ratings, model evaluation or adaptation results are available for these pilots.

**Resume here.** First construct pairs in which the query or the source of evidence changes the answer while the other visible information stays fixed. Then check that each context can independently change the answer on the same pair of records. Preserve the current pilots as regression tests.

## Research question

When do two records receive the same decision across a specified set of contexts? Can a model answer that question directly, and does its answer match the comparison induced by its separate judgments?

For a fixed query and policy decision D, records x and y are equivalent on G if D(x,c) = D(y,c) for every c in G. Both decisions may change together and still be equal. Adding a context can split an equivalent pair. It cannot merge a pair that already differs. Replacing a context is a separate intervention.

The reference relation, the model's direct answer and the relation computed from independent model answers are three separate measurements. Check agreement and correctness separately. A model can agree with itself twice and still be wrong. These observations do not identify a shared neural computation or measure revision across a conversation.

## What exists

| Work | Snapshot and purpose |
|---|---|
| [Historical v1](versions/v1/README.md) | Five domains, 500 entities and 2,500 teacher-labeled judgments. The distinction between the teacher's information and the visible features motivated explicit rules and unknown outcomes. |
| [Controlled v2](docs/controlled_data.md) | Ten domains, 70 predicates and 70 contexts. Enumerated 1,080 complete and 3,604 single-gap records, yielding 32,788 reference decisions. Selected 18,508 questions across six tasks, split 12,591 / 1,966 / 3,951. |
| [Matched study](docs/matched_study.md) | 40 blocks × 16 questions, plus 160 ordering checks. Each block holds the pivot and policies fixed while changing one background feature. The joint score requires two comparisons and eight complete decisions. Masked decisions and pre-priority conflicts are scored separately. |
| [ConceptNet conflict pilot](docs/conceptnet_probe.md) | 14 paths, 950 questions. Examine signed evidence, priority and irrelevant edits. A subtype-first program gets 504/600 decisions but zero of 31 complete split comparisons. |
| [ConceptNet withdrawal pilot](docs/paper_experiments.md) | 60 other paths, 300 normalized edges and 312 assertions. Plain and matched versions reuse those paths. The matched version has 1,200 decisions, 720 targeted comparisons and 240 unrelated controls. Its structured and prose forms express the same 2,160 tasks. |
| [Function holdout](evaluation/structure.py) | Two training conditions of 1,125 rows each. The strict condition removes all six test decision functions and three nonconstant conflict functions under the stated symmetries. The test has eight blocks across plants and smartphones. |
| [Researcher kit](docs/study_kit.md) | Anonymous questions, separate keys, grouped scoring, order controls, [reader forms](evaluation/review_study.py), [path review](evaluation/review_withdrawals.py) and a reproducible [adversarial audit](evaluation/reviewer_audit.py). |

The selected questions, matched blocks, held-out subset and repeated renderings share data. Their counts cannot be added to estimate independent sample size. ConceptNet supplies assertions. CDR specifies eligibility, withdrawals, priorities and the target labels. An unknown outcome can reflect insufficient information or a priority tie. Retain these reasons separately.

## Mock review and response

One assistant simulated three perspectives on the project materials. The recommendations use a six-point scale. These are working judgments about the design, without a completed manuscript or external peer review.

| Perspective | Recommendation | Finding and response |
|---|---|---|
| R1 · Contribution | 3/6 · Weak reject | A program reading both policies and executing one scores 76/80 on direct comparisons and 514/536 on the full v2 context-scope test. In 56/80 pilot questions one policy omits the pivot, making a single calculation sufficient. The program gets 20/24 where both mention it. Test both views independently and demonstrate what direct versus induced judgments reveal beyond contrast accuracy and repeatability. |
| R2 · Validity | 2/6 · Reject | A query- and role-blind count rule solves all 2,160 items and all 180 joint panels in each matched rendering. The earlier 50% bound holds only for the specified token bags on targeted comparisons. Construct opposite-label pairs under each omitted input and report the bound for that specific omission. |
| R3 · Generalization | 2/6 · Reject | The arms have equal answer counts but opposition appears in 360 versus 658 training questions. Tie priority appears in 133 versus 209. Each arm reuses 24/26 test component occurrences. Isolate exposure and complexity before attributing a gain to transfer. One block moves test accuracy by 12.5 percentage points. |

**Working decision.** Lead with measurement validity. Keep transfer exploratory until there are independent families and a credible control. The [related work comparison](docs/matched_study.md) covers contrast sets, rule reasoning and updates. The open contribution is whether the linked measurements expose errors conventional scores miss.

### The counterexample to keep

Let S be active subtype evidence, C matching category evidence and L a retained membership link. The permissive policy is `S OR (C AND L)`. The query always names the only repeated target. A program can count retained rows with that repeated target or with no target, then require two rows under the permissive policy and three under the strict policy.

| Edit with L absent | Permissive reference | Count rule |
|---|---|---|
| Withdraw category evidence, 110 → 100 | yes → yes | yes → unknown |
| Withdraw subtype evidence, 110 → 010 | yes → unknown | yes → unknown |

State 100 alone distinguishes the two permissive rules and is absent from the matched pilot. The audit creates 60 pairs each for query changes and role exchanges in both decisions and comparisons. The count rule passes 240/480 items and **0/240 complete pairs**. Of the 480 structured prompts, 120 already occur verbatim in the pilot. All use its paths. These cases demonstrate a defect and a possible repair. They provide no evidence of how an LLM behaves.

## Next experiments in priority order

1. **Repair the graph diagnostic.** Cover all eight S/C/L states and 12 one-claim withdrawal edges per policy. Include equally frequent candidate targets, query switches, role exchanges and irrelevant edits. Vary whether an edit changes the answer. For each missing field, group identical remaining inputs and sum the majority-label counts over groups, divided by N. Report this deterministic ceiling, paired accuracy and coverage separately for each omission.
2. **Test both views.** For one record pair choose two preserving policies A and B and two separating policies C and D. Require distinct functions and a pivot that matters somewhere under each. Cross AB, AD, CB and CD. Only AB preserves equality, so always answering no scores 3/4. Report all-four correctness and the four cells separately. Only 129/3,604 existing pairs qualify before deduplication, including 11 plant pairs and zero smartphone pairs. Add independently authored policy families.
3. **Freeze and validate.** Obtain blind ratings of senses, hierarchy and alternatives, then independently check clarity and answers. Record disagreements and exclusions. Freeze new paths, families, templates and hashes. Keep entire families and variants together. Preserve the old source IDs and manifests.
4. **Test the proposed contribution.** Before model evaluation, choose a primary endpoint and reporting unit. A candidate is the paired difference in direct and induced accuracy by family. Also report both directions of disagreement, shared errors, joint correctness, order sensitivity and retest noise. Compare multiple model families, graph vocabulary and aliases, with independent calls. Quantify uncertainty over independent families.
5. **Revisit transfer and sharing.** Exact matching of wholly exposed and unexposed exercises on task, answers, masks, opposition, priority, disjunction and literal count leaves at most 234 rows per arm. Consider new policies before training. Prepare an anonymized scoring example, separate keys, provenance, licensing and AI-use disclosure before any submission or distribution.

## Local evidence and replay

On the development machine, `runs/` holds the detailed review at `icml-review/REVIEW.md`, the counts at `icml-review/results/audit.json`, and the labeled cases at `icml-review/results/counterexamples.jsonl`. These files are ignored by Git. The [experiment guide](docs/paper_experiments.md) describes rebuilding the inputs. With the existing local pilots, run the commands below from the project root. The audit requires a fresh output directory.

```bash
.venv/bin/python -m evaluation.reviewer_audit --source-id v2_controlled --output runs/icml-notes-replay
diff -r runs/icml-review/results runs/icml-notes-replay
```
