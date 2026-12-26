# CDR matched study · private pilot 1

Can a model tell when a feature becomes decisive, and does its answer match the decisions it makes on each record independently?

This English evaluation kit contains 40 matched blocks from ten fictional policy domains. The 640 primary questions are correlated measurements. The optional 160 reordered prompts repeat comparisons. The kit includes reference answers for local scoring. It has no model results or independent review yet. Use a separate, answer-free packet for human review.

## Try it offline

Use Python 3.10 or newer in the extracted folder. The following commands need only the standard library. They make no model calls.

```bash
python3 score.py --baseline reference
python3 score.py --baseline support-only --save-predictions example.jsonl
python3 score.py --predictions example.jsonl --details
```

The first command independently recomputes all targets using the visible questions. The second ignores every opposing rule. The third scores the saved predictions, including errors and results per domain. The file must be new when saving predictions.

## Run an evaluation

Use one fresh conversation per entry in `questions.jsonl`. Only pass `messages` to the model. Keep the ID on the client. The files `groups.json` and `answers.jsonl` are for scoring only. The following example assumes your own function `predict(messages)` returns a parsed JSON object.

```python
import json
from pathlib import Path

with Path("predictions.jsonl").open("x", encoding="utf-8") as output:
    for line in Path("questions.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        prediction = predict(row["messages"])
        output.write(json.dumps({"id": row["id"], "prediction": prediction}) + "\n")
```

Each prediction must contain exactly `yes`, `no` and `unknown`. Set one to 1 and the rest to 0. The scorer accepts rows in any order and rejects duplicate, missing, unexpected or malformed predictions. Preserve raw responses. Report invalid attempts and any retry policy. Never turn a parse failure into an unknown judgment.

```bash
python3 score.py --predictions predictions.jsonl --details > results.json
```

## Read one block

Imagine a display admits a record meeting the listing criteria. Under a second policy a valid exception can veto admission. The exception requires an authorization and a qualifying reason. The compared records differ only in whether a qualifying reason exists.

| Background | Initial decisions | Second decisions | Same throughout? |
|---|---|---|---|
| Authorization absent | yes, yes | yes, yes | yes |
| Authorization present | yes, yes | yes, no | no |

Each block changes one background feature and keeps the pivot and the two policies fixed. The other possibility for a preserved pair is that both answers change together. In an open split, one answer becomes unknown. Equality concerns the two records within each context.

Each arm has six independent decision questions covering the two contexts and three pivot values (false, true, uncertain). It also has a conflict question for the uncertain record under the second policy and a direct equivalence question covering both policies. The direct prompt may show the contexts or records in either order. In `groups.json` the order is always initial then second, with false, true and uncertain within each row. An explicit unknown is a possible answer. A missing prediction is a file error.

## Interpret the scores

| Field | Unit | Pass condition |
|---|---|---|
| complete_decisions | 320 questions | Correct decision with all features supplied |
| masked_decisions | 160 questions | Correct decision with one uncertain feature |
| conflict | 80 questions | Correctly detect joint activation across admissible completions before priority |
| direct | 80 comparisons | Direct equivalence answer matches the reference |
| implied | 80 comparisons | Equality computed from four independent complete decisions matches the reference |
| direct_agrees_with_implied | 80 comparisons | Both routes give the same answer, possibly the wrong one |
| agree_but_wrong | 80 comparisons | Both routes give the same wrong answer. Lower is better |
| direct_pair / implied_pair | 40 blocks | Both preservation and separation are recognized by the indicated route |
| joint_exact | 40 blocks | Both direct comparisons and all eight underlying complete decisions are correct |
| all_sixteen | 40 blocks | The previous test plus all four masked decisions and both conflict probes |

Report direct accuracy, implied accuracy and joint_exact together. Grounded_pair is a stringent joint measure. Any error among ten answers fails a block, so the gap from individual accuracy alone cannot establish a distinct cognitive deficit. Inspect the disagreement cases, errors shared by both routes, and the separate mask and conflict probes.

## Optional ordering checks

Run the same predictor separately on `order-questions.jsonl`, saving the 160 keyed outputs to `orders.jsonl`. These checks reverse the context order or swap the two records in both contexts. Neither transformation changes the answer. Report the number of predictions that changed and the number correct under both presentations for each transformation. Baseline commands include these checks automatically. A saved example prediction file covers the main 640 questions only.

```bash
python3 score.py --predictions predictions.jsonl --order-predictions orders.jsonl
```

The baseline `--baseline first-view` reads only the first listed policy on comparison questions. Additional checks are `--baseline always-equal`, which forces both comparison answers to yes, and `--baseline mask-means-unknown`, which answers unknown whenever a decision has an uncertain feature. Both follow the reference elsewhere. They isolate specific failure modes.

## Scope and provenance

The source is a finite enumeration of v2 policy rules. Each domain contributes two blocks with a yes/no split and two with a split involving unknown. One background preserves equality and the other breaks it. The second policy contains an opposition rule. Selection prefers examples where both stable answers change together as well as cases where neither changes. No complete world appears in more than one block in a domain.

All 40 blocks are evaluation items. The partition field records the domain's role in the optional screened adaptation experiment (28 blocks from training domains, four from the validation domain and eight from held-out domains). Only use the screened adaptation files when testing transfer. The original v2 export can contain these cases. The two held-out domains share a policy grammar with the other eight.

The pilot has few domains and reuses rule structures. It measures consistency with specified decisions. It does not identify shared neural states, measure multi-turn revision, or establish anything about real people or the law. Report counts by domain and block. Do not use 640 as an independent sample size. Record the manifest version, file hashes, model revision, prompts, decoding settings, retries and prior exposure with each result. This kit excludes ConceptNet. Its graph evidence and reuse terms are documented separately in the repository.
