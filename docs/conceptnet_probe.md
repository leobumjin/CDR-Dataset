# Can two cases stop being equivalent when the context changes?

A rule that always prefers subtype evidence gets **504 of 600 decisions right** in this pilot. It gets **0 of 31** comparisons right on both sides of a change that breaks equivalence. This is a deterministic baseline. It demonstrates why a high individual score can miss the behavior of interest. No language model was run.

Take two records with the same category evidence against being solid. Only the first also has subtype evidence supporting solidity. These are controlled views of the same ConceptNet path through ice and water.

| Visible evidence for solidity | Category first | Subtype first | Equal priority |
|---|---|---|---|
| Negative category claim and positive subtype claim | No | Yes | Unknown |
| Only the negative category claim | No | No | No |
| Neither target claim | Unknown | Unknown | Unknown |

Both of the first two records give no under category priority. Adding subtype priority to the comparison separates them. Withholding the unrelated property *cold* changes neither decision. This test separates the ability to ignore a distraction, the ability to detect a conflict and the ability to resolve that conflict under a stated rule.

## How this builds on previous work

| Precedent | What the pilot uses | What CDR tests |
|---|---|---|
| [ConceptNet 5.5, Speer et al.](https://arxiv.org/abs/1612.03975) and the [relation inventory](https://github.com/commonsense/conceptnet5/wiki/Relations) | An IsA path and signed assertions about the same property or ability | How a specified policy combines evidence at two levels |
| [CommonsenseQA, Talmor et al.](https://aclanthology.org/N19-1421/) | Alternative targets sharing a source and relation | Whether dropping the unrelated target preserves every answer |
| [Penguins Don't Fly, Allaway et al.](https://aclanthology.org/2023.eacl-main.192/) | Generic statements, supporting instances and exceptions | Whether the same exception defeats, suspends or leaves a decision unchanged |
| [Do Language Models Rethink After Retraction?, Park et al.](https://arxiv.org/abs/2611.37980) | Hold the query fixed and remove a piece of evidence | Whether the surviving evidence suffices to preserve the answer |
| [Lifted State Hypothesis, Park and Choi](https://arxiv.org/html/2607.19360v2) | Specify the computation and context scope before comparing samples | Find a context where two otherwise matching decision profiles differ |

For a fixed query, write D(x,c) for the decision obtained from the visible record x using policy c. Two records agree on scope G exactly when D(x,c) equals D(y,c) for every c in G. Widening G can split a pair and can never merge an already separated pair. The split score requires getting both the smaller and the larger scope right. The preservation score checks the complementary cases. These are observable decisions of a specified program. Inferring shared model representations or measuring multi-turn belief revision would require additional experiments.

The [withdrawal experiment](paper_experiments.md) adds a separate, endpoint-disjoint set of 60 paths. It tests backup evidence and status changes with matched word counts.

## What comes from the graph

The [generator](../evaluation/conceptnet.py) uses 14 hand-selected paths with 12 distinct relation and target pairs. It reads every matching assertion in the pinned [ConceptNet 5.7.0 download](https://github.com/commonsense/conceptnet5/wiki/Downloads). It retains only English endpoints, strips a final noun tag for joining, and makes no synonym, plural or word-sense substitutions. Alternate URIs stay in the evidence record. Edge weights are preserved for auditing and have no role in priority or confidence.

1. Require an explicit subtype IsA category assertion. Collect the positive and negative forms of CapableOf or HasProperty at both levels for the chosen target. Include both polarities when both occur.
2. Require a category claim with the same relation and a different target. The experiment declares this target irrelevant. This is a narrow test of matching the requested predicate.
3. Represent direct negative evidence only when the negative edge is present. For example, the source supplies both HasProperty and NotHasProperty for water and clarity. Conflicting graph statements may reflect different interpretations or annotation noise.
4. One path has a separate lexical assumption. The graph connects penguin to flightless bird through IsA. CDR maps that assertion to a flightless trait and states the rule against flying in the prompt. No direct negative flight assertion was used for penguin. To examine direct graph evidence alone, exclude records containing the trait and all comparisons using such records.
5. Hold membership fixed and enumerate every subset of the other observations. Withholding a claim removes it. No negative claim is created by omission. An anonymous record consists of zero or more category and subtype relation–target pairs. All paths with identical visible evidence and query share one record. Subject names, edge IDs, provenance and labels remain outside the question.

The graph supplies claims. CDR supplies the five policies, masking interventions, lexical rule and targets. Category-only and subtype-only policies restrict eligibility. Category-first and subtype-first use the first level with matching evidence. Equal priority pools both levels. An empty eligible set leaves the answer open, as do opposing signs at the winning level. Of 218 open decisions, 180 have no eligible evidence and 38 have unresolved conflict. This open-world convention differs from the explicit default refusal in the [controlled v2 tasks](controlled_data.md).

## Evaluation protocol

The 61 source assertions yield 120 unique anonymous records and 950 questions after masking and deduplication. Each record has five decision questions and one conflict question. The 46 record pairs include 30 single target withdrawals, 14 irrelevant withdrawals and two comparisons of full sibling descriptions. Each pair gets five scope questions. The smallest scope for the expansion metric contains only the category-only policy. Each expansion adds one of subtype-first, equal priority or subtype-only. A single subtype-first question is included separately.

| Diagnostic | Always use subtype first |
|---|---:|
| Individual decisions | 504 / 600 |
| Correct on all five policies for a record | 50 / 120 |
| All five correct when the answer varies | 0 / 70 |
| Equivalence questions | 151 / 230 |
| Both scopes correct when equivalence breaks | 0 / 31 |
| Both scopes correct when equivalence is preserved | 60 / 107 |

The baseline reads the signs correctly, so conflict detection before priority is trivial for it. A fixed policy cannot predict a split when scope widens. The 31 comparisons reuse paths and initial questions. Treat these results as a diagnostic of metric sensitivity. The sample is small, curated, imbalanced and contains disputed assertions. There are only two direct sibling comparisons. Using the same edge in many masks supplies experimental controls without increasing independent evidence.

Reserve this entire probe for evaluation. The training and test inputs in [catalog v2](controlled_data.md) share a policy grammar. This pilot changes both the evidence format and the policy language. A drop here could be due to either change. Before a model study, freeze the selection rules and acquire independent review of the hierarchy, meaning of each target, applicability of the generic, lexical assumption and conflicts. Compare model scores before and after controlled training with the same prompt format. Include a format-matched control and report outcomes separately by source path and evidence type. A larger study should separate connected concept families across development and evaluation and estimate uncertainty over families.

### Direct and implied equivalence

The checker links each direct comparison to the individual decision questions about the same evidence and policies. It reports whether those predictions imply the same answer, whether both routes agree on an incorrect answer, and whether the comparison and every component decision are correct. In the fixed baseline both routes agree on all 230 questions, including 79 shared mistakes. Of the 138 two-context questions, 45 have a correct comparison and four correct decisions. See the [matched study](matched_study.md) for the related controlled experiment. Report the two protocols separately.

## Reproduction

From the repository root, use the same Python environment as the controlled generator. The scripts require no inference backend. The input is about 475 MiB. The program verifies its SHA-256 before reading the assertions.

```bash
mkdir -p data/conceptnet
curl --fail --location --continue-at - \
  --output data/conceptnet/conceptnet-assertions-5.7.0.csv.gz \
  https://s3.amazonaws.com/conceptnet/downloads/2019/edges/conceptnet-assertions-5.7.0.csv.gz
.venv/bin/python -m evaluation.conceptnet --output runs/conceptnet/my_probe
.venv/bin/python -m evaluation.check_conceptnet runs/conceptnet/my_probe
```

The default output directory is `runs/conceptnet/pilot`. Reruns require a new directory. The generator builds a standalone evaluation set outside the catalog and releases.

| Local file | Intended use |
|---|---|
| questions.jsonl | Send only the user message to the model |
| answers.jsonl | Aligned one-hot masses, kept outside the question |
| index.jsonl | Reason, view numbers and scope for each question |
| profiles.json | Original paths, evidence mapping, view membership, outcomes and conflict status |
| provenance.json | Source checksum, original assertion URIs and unmodified metadata including contributors and licenses |
| manifest.json | Counts, review status and file checksums |

The [checker](../evaluation/check_conceptnet.py) reconstructs every decision from the visible inputs, checks the hashes and scores the fixed baseline. To score external predictions, append `--predictions path/to/predictions.jsonl`. Supply one JSON object per question in order, with exactly yes, no and unknown, one at 1 and the others at 0. Invalid predictions fail validation.

### Attribution

[ConceptNet 5](https://conceptnet.io) is available from the Commonsense Computing Initiative under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The pilot selects and transforms assertions as described above. The local provenance preserves the original source datasets, credits and license fields. See the [ConceptNet attribution and sharing guidance](https://github.com/commonsense/conceptnet5/wiki/Copying-and-sharing-ConceptNet) before redistributing derived data. No graph dump or pilot output is committed to this repository.
