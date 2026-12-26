"""Build anonymous, matched supervision from controlled policy decisions."""
import json
from collections import defaultdict
from itertools import combinations

from src.catalog.opinions import TASK_LABEL_SCHEMA, COMPONENTS, validate_opinion
from .policy import OPINIONS


QUESTIONS = {
    'decision': 'Decide the query. Use unknown for an open decision.',
    'conflict': ('Before applying priority, do both support and opposition hold? '
                 'Return yes if both fire in every admissible completion, no if they never '
                 'fire together and unknown otherwise.'),
    'comparison': ('Compare the two records within each view. Return yes if their decisions '
                   'match in every view and no if any view distinguishes them. Two open decisions match.'),
    'policy_equivalence': ('Return yes if these contexts give identical decisions for every admissible '
                           'complete record, and no if any such record distinguishes them. '
                           'Treat an open decision as distinct from both yes and no.'),
}


def balanced_cells(policy, rng, kind):
    """Within each context, use equal answer counts and rotate through distinct reasons."""
    for c in policy.contexts:
        if kind == 'conflict' and 'opposition' not in policy.rules[c]:
            continue
        buckets = {y: defaultdict(list) for y in COMPONENTS}
        for vector, row in policy.table.items():
            decision = row[c]
            y = decision.outcome if kind == 'decision' else policy.conflict(vector, c)
            buckets[y][decision.reason, '?' in vector].append(vector)
        size = min(sum(map(len, by_reason.values())) for by_reason in buckets.values())
        if not size:
            raise ValueError(f'Context lacks an answer class: {policy.task_id}/{c}/{kind}')
        for outcome, by_reason in buckets.items():
            queues = list(by_reason.values())
            for q in queues:
                rng.shuffle(q)
            rng.shuffle(queues)
            for _ in range(size):
                q = queues.pop(0)
                yield q.pop(), c, outcome
                if q:
                    queues.append(q)


def encode(body):
    return json.dumps(body, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def example(policy, kind, facts, contexts, target, restrict=None):
    binding = policy.binding
    views = []
    for i, c in enumerate(contexts):
        view = {'context': policy.contexts[c]['description'], 'policy': policy.rules[c]}
        if facts is not None:
            view['features'] = facts[i]
        views.append(view)
    info = {
        'query': binding['query_template'],
        'instructions': binding['target_definition'],
        'feature_definitions': {f['name']: f['description'] for f in policy.features},
        'feature_encoding': '1 means true, 0 means false, ? permits either value.',
        'forbidden_combinations': policy.forbidden,
        'views': views,
        'task': QUESTIONS[kind] + ' Return only the JSON masses, one at 1 and the others at 0.',
        'task_label_schema': TASK_LABEL_SCHEMA,
    }
    if restrict is not None:
        info['fixed_features'] = restrict
        info['task'] = ('Consider only complete records matching the fixed features. All other predicates '
                        'may vary subject to the forbidden combinations. ' + info['task'])
    return {'messages': [{'role': 'user', 'content': encode(info)},
                         {'role': 'assistant', 'content': encode(validate_opinion(target))}]}


def rows(policy, ids, design, rng):
    """Each message has a separate index entry for scoring and grouped analysis."""
    def record(x):
        return dict(zip(policy.names, x, strict=True))

    for kind in ('decision', 'conflict'):
        for x, c, outcome in balanced_cells(policy, rng, kind):
            yield ({'kind': kind, 'task_id': policy.task_id, 'sample_id': ids[x],
                    'context': c, 'reason': policy.table[x][c].reason},
                   example(policy, kind, [record(x)], [c], OPINIONS[outcome]))

    # Use all positive context pairs plus an equal number of distinct negatives.
    same = [pair for block in design['equivalent_contexts'] for pair in combinations(block, 2)]
    different = [r['contexts'] for r in design['counterexamples']]
    size = min(len(same), len(different))
    for outcome, pairs in [('yes', same), ('no', different)]:
        for pair in rng.sample(pairs, size):
            contexts = rng.sample(pair, 2)
            yield ({'kind': 'policy_equivalence', 'task_id': policy.task_id, 'contexts': contexts},
                   example(policy, 'policy_equivalence', None, contexts, OPINIONS[outcome]))

    for index, group in enumerate(design['scopes']):
        contexts = rng.sample(group['contexts'], 2)
        for number, q in enumerate(group['questions']):
            yield ({'kind': 'restricted_equivalence', 'task_id': policy.task_id, 'group': index,
                    'question': number, 'contexts': contexts},
                   example(policy, 'policy_equivalence', None, contexts, q['target'], q['restrict']))

    reverse = {sid: x for x, sid in ids.items()}
    for index, group in enumerate(design['comparisons']):
        # Both controls receive the same permutation. Neither view is a privileged position.
        order = rng.sample([0, 1], 2)
        sides = rng.sample([0, 1], 2)
        contexts = [group['contexts'][j] for j in order]
        for number, question in enumerate(group['questions']):
            views = [question['before'], question['after']]
            facts = [[record(reverse[views[j][s]]) for s in sides] for j in order]
            yield ({'kind': 'feature_probe' if group['probe'] else 'context_scope',
                    'task_id': policy.task_id, 'group': index, 'question': number,
                    'view_order': order, 'side_order': sides},
                   example(policy, 'comparison', facts, contexts, question['target']))
