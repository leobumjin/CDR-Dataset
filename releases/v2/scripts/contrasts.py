"""Paired tests of answer equivalence over specified contexts and interventions."""
from collections import defaultdict
from itertools import combinations, permutations, product

from .policy import OPINIONS, set_value


def compare(policy, ids, rng):
    """In each pair of questions, only one background predicate changes.

    Each question compares two samples differing in one pivot. Both answers agree
    initially. After the specified change they agree in one question and split in
    its matched control. Limit repeated backgrounds for the same experiment.
    """
    pools = defaultdict(dict)
    for gap, (off, _) in policy.panels.items():
        i = gap.index('?')
        for a, b in permutations(policy.contexts, 2):
            if policy.invariant(gap, a):
                pools[i, a, b, None, policy.table[off][a].outcome][gap] = (gap, policy.invariant(gap, b))
        for j, bit in enumerate(gap):
            if bit == '?':
                continue
            changed = set_value(gap, j, '1' if bit == '0' else '0')
            if changed not in policy.panels:
                continue
            for a in policy.contexts:
                if policy.invariant(gap, a):
                    pools[i, a, a, j, policy.table[off][a].outcome][gap] = (changed, policy.invariant(changed, a))

    groups = []
    used = set()
    for (i, first, second, probe, _), pool in pools.items():
        # Match on pivot, contexts, probe, starting answer and probe direction.
        # A single differing background bit isolates what activates the split.
        candidates = list(pool.items())
        rng.shuffle(candidates)
        for gap, (changed, equal) in candidates:
            if equal:
                continue
            for k in rng.sample(range(len(gap)), len(gap)):
                bit = gap[k]
                if k in (i, probe):
                    continue
                other = set_value(gap, k, '1' if bit == '0' else '0')
                if other not in pool or not pool[other][1]:
                    continue
                keys = [frozenset(((first, start), (second, pool[start][0])))
                        for start in (gap, other)]
                if used.intersection(keys):
                    continue
                used.update(keys)

                def member(start, end, outcome):
                    return {'before': [ids[v] for v in policy.panels[start]],
                            'after': [ids[v] for v in policy.panels[end]],
                            'target': OPINIONS[outcome]}
                groups.append({
                    'task_id': policy.task_id,
                    'contexts': [first, second],
                    'pivot': policy.names[i], 'background_change': policy.names[k],
                    'probe': policy.names[probe] if probe is not None else None,
                    'questions': [member(gap, changed, 'no'), member(other, pool[other][0], 'yes')],
                })
                break
            else:
                continue
            break
    return groups


def scoped_comparisons(policy, design, ids, rng):
    """Find one-bit changes to a subpopulation that break context equivalence.

    Use a truth-table bitset per predicate and per difference set. Require at
    least two complete records on each side so this remains a universal query.
    """
    full = (1 << len(policy.worlds)) - 1
    masks = [sum(1 << n for n, w in enumerate(policy.worlds) if w[j] == '1')
             for j in range(len(policy.names))]
    scopes = {}
    for width in (1, 2):
        for cols in combinations(range(len(masks)), width):
            for bits in product('01', repeat=width):
                domain = full
                for j, bit in zip(cols, bits):
                    domain &= masks[j] if bit == '1' else full ^ masks[j]
                if domain.bit_count() >= 2:
                    scopes[cols, ''.join(bits)] = domain

    result = []
    for item in design['counterexamples']:
        a, b = item['contexts']
        diff = sum(1 << n for n, w in enumerate(policy.worlds)
                   if policy.table[w][a].outcome != policy.table[w][b].outcome)
        for width in (1, 2):
            choices = []
            for (cols, bits), domain in scopes.items():
                if len(cols) != width or domain & diff:
                    continue
                for k, bit in enumerate(bits):
                    other = set_value(bits, k, '1' if bit == '0' else '0')
                    witnesses = scopes.get((cols, other), 0) & diff
                    if witnesses:
                        choices.append((cols, bits, other, witnesses))
            if not choices:
                continue
            cols, same, different, witnesses = rng.choice(choices)
            witness = policy.worlds[witnesses.bit_length() - 1]
            result.append({'contexts': [a, b], 'counterexample': ids[witness],
                           'questions': [{'restrict': {policy.names[j]: bit for j, bit in zip(cols, bits)},
                                          'target': OPINIONS[y]}
                                         for bits, y in [(same, 'yes'), (different, 'no')]]})
    return result
