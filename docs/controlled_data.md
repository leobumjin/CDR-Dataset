# Context-dependent decisions and computational equivalence

Catalog v2 is a local controlled experiment. It retains the ten v1 feature groups and their 70 predicate IDs. Each predicate now has a precise binary interpretation. Each group has one fictional task and seven contexts, including two with equivalent decisions. For example, the bird query concerns eligibility for an exhibition roster. No rule here makes a factual prediction about an animal, a person, a product or real law.

## What the learner sees

Each training row contains a user message with the question, seven definitions, visible records, constraints and the applicable policy or policies. The assistant message contains only the three task masses. The training objective here is exact classification. A committed outcome assigns one unit to yes or no. An open outcome assigns one unit to unknown. This is a convention for this experiment. It does not calibrate the continuous opinions in the v1 sampler.

| Question | Held fixed | Changed | Answer criterion |
|---|---|---|---|
| Decision | Record and policy | None | Apply the rule to the admissible completions |
| Conflict | Same input as a decision | Ask about activation before priority | Both rules fire in all, none or some completions |
| Context scope | Two records differing in one feature | The same two contexts for both records | Both records agree in every view |
| Feature probe | Two records and one context | Change a second feature for both records | Both records agree before and after the edit |
| Policy equivalence | All admissible complete records | Two policies | Both policies agree throughout this domain |
| Restricted equivalence | Complete records matching one or two fixed predicates | Two policies | Both policies agree throughout this subset |

Let D(x,c) be the **specified** decision for features x and context c. The reference profile of x on a scope G is the ordered sequence of D(x,c) for c in G. Two samples are equivalent for that observation when their profiles agree. Widening the scope can separate members of a profile. The dual test fixes a set of records and compares two contexts across it. This follows the computation-relative viewpoint in [Park and Choi, §3](https://arxiv.org/html/2607.19360v2). The labels characterize observable behavior of the reference program. Establishing shared neural states would require separate model experiments.

The [ConceptNet evaluation pilot](conceptnet_probe.md) applies the same scope comparison to graph-derived evidence. It holds out all graph examples and stores source statements separately from CDR assumptions and labels.

The [matched study](matched_study.md) selects disjoint evaluation blocks from this enumeration and screens the adaptation data for overlap, including the complete records behind uncertain inputs. Use the screened files for that experiment.

## Worked example

Fix the basic offence elements as satisfied and consent as absent. Only two fields can trigger the official exception. A is authorization and S is necessary damage within its scope. Here the ordinary case always gives yes.

| A | S | Official exception wins | Equal priority | Charge wins | Conflict before priority |
|---|---|---|---|---|---|
| False | Unknown | Yes | Yes | Yes | No |
| True | False | Yes | Yes | Yes | No |
| True | Unknown | Unknown | Unknown | Yes | Unknown |
| True | True | No | Unknown | Yes | Yes |

Thus S is irrelevant with A false. With A true, it distinguishes a retained charge, an unresolved case and a defeated charge. Comparing an ordinary situation with a suspended mandate reveals a second distinction. The final decision agrees for every legal vector, even though the suspended mandate can activate an opposing rule. The audit records a complete input witnessing that difference. See the [exact policies](../catalog/v2/tasks/guilt.yaml).

## How examples are constructed

1. Enumerate the seven binary predicates. Filter the declared forbidden conjunctions. For example, a 5 km result implies a 100 m result in the same test. These constraints define the experiment, with no claim of exhaustive real-world consistency.
2. For each pair differing in one bit, insert the corresponding explicitly uncertain record. Both completions must be admitted. In chat prompts, 0 and 1 mean known false and true, and ? marks the unknown bit. In the source these are the three vertices of the belief, disbelief and uncertain simplex. An absent key still means no observation was supplied.
3. Apply the policy to complete cases first. Negation binds before conjunction, which binds before disjunction. No support gives no. Support alone gives yes. Simultaneous support and opposition follow the specified priority, with an unresolved tie giving unknown. Agreement of all completions preserves the answer. Disagreement gives unknown.
4. Track decisive missing information, a definite conflict with a tie, and a gap that changes whether a tie applies separately. A decision can also stay fixed while the reason changes. A pair of complementary claims about one predicate is never inserted as two inconsistent feature values.
5. Match two comparison questions on pivot, initial decision, contexts and intervention. Change one background feature between the two questions. Exactly one question splits after the change. Present the views and record positions in the same randomized order for both controls. For restricted policy comparisons, change one restriction and retain a counterexample to equivalence.
6. Keep the exhaustive source. Select equal numbers of yes, no and unknown for each decision context and each applicable conflict context. Rotate among available reasons. Equivalence tasks use equal yes and no counts. Training, validation and test hold out entire feature groups. They share the policy grammar.

## Reproduce the experiment

Use Python 3.10 or newer with the base requirements. No API keys, model weights or GPU are needed. Source IDs are immutable. A dry run checks the build without writing the source, training rows or registry.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
bash releases/v2/shells/prepare_controlled.sh --dry-run
bash releases/v2/shells/prepare_controlled.sh --source-id my_controlled_run --seed 2027
.venv/bin/python -m src.catalog --catalog-version v2 source my_controlled_run
.venv/bin/python evaluation/check_controlled.py runs/controlled/my_controlled_run
```

The default ID is `v2_controlled`. The source under `labels/generated/<source_id>/` freezes the catalog, samples, opinion labels, provenance and a summary. Its `design.json` contains the profiles, equivalent context sets, distinguishing examples, rule activations, single-feature panels, matched comparison groups and restricted domains. The export under `runs/controlled/<source_id>/` contains one chat JSONL and a separate aligned index per split. Each index row points back into the design. Group and question numbers are zero-based. Keep indexes and assistant answers out of model inputs at evaluation time.

### Default run

The exhaustive source contains 1,080 complete records and 3,604 explicit single gaps, giving 32,788 context judgments. Answer the six questions above using the following selected examples.

| Split | Held groups | Decision | Conflict | Context scope | Feature probe | Policy equivalence | Restricted equivalence | Total |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Train | Birds, foods, garments, humans, kitchenware, legal cases, mammals | 6,951 | 3,462 | 1,424 | 364 | 28 | 362 | 12,591 |
| Validation | Cars | 1,080 | 576 | 220 | 32 | 2 | 56 | 1,966 |
| Test | Plants, smartphones | 2,157 | 1,134 | 536 | 40 | 4 | 80 | 3,951 |

The independent checker reads the visible prompts and re-evaluates all answers. A successful check establishes consistency with the written rules. The rules have no independent human review. Report accuracy by question and group, the fraction of matched pairs with both answers correct and errors by uncertainty cause. The unrestricted policy comparison has just four test questions. Report its counts separately. Repeated views of a case do not constitute independent observations. The examples compare specified views, with no history of a prior assistant answer. They measure contextual decisions and equivalence, not sequential belief revision.
