"""Audit reuse of whole Boolean-input functions in the matched adaptation protocol."""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import permutations, product, groupby
import json
from pathlib import Path
import random
import tempfile

from evaluation.check_controlled import check, complete
from evaluation.conceptnet import digest
from evaluation.score_study import choice, order_variants, read, verify
from src.catalog.io import write


def canonical(table):
    """Canonicalize the output string under permutation and independent negation of inputs."""
    n = len(table).bit_length() - 1
    if len(table) != 1 << n:
        raise ValueError('Expected a power of two truth-table rows')
    # Inessential axes do not distinguish rules. Cofactor counts constrain possible axis
    # orders and orientations. Enumerate all remaining symmetries, retaining the full table.
    axes = []
    for j in range(n):
        bit = 1 << j
        if all(y == table[i ^ bit] for i, y in enumerate(table)):
            continue
        counts = [tuple(sorted(Counter(y for i, y in enumerate(table) if bool(i & bit) == side).items()))
                  for side in (False, True)]
        axes.append((tuple(sorted(counts)), bit, counts[0] > counts[1], counts[0] == counts[1]))
    groups = [list(group) for _, group in groupby(sorted(axes), key=lambda item: item[0])]
    best = None
    for choices in product(*(permutations(group) for group in groups)):
        order = [a for part in choices for a in part]
        offsets = [0]
        for _, bit, _, _ in order:
            offsets += [i | bit for i in offsets]
        for flips in product(*[(0, bit) if tied else (bit if reverse else 0,)
                               for _, bit, reverse, tied in order]):
            base = sum(flips)
            candidate = ''.join(table[base ^ i] for i in offsets)
            if best is None or candidate < best:
                best = candidate
    return best


@lru_cache(maxsize=None)
def signatures(encoded):
    rule = json.loads(encoded)
    expressions = (rule['support'], rule.get('opposition', ''))
    variables = sorted({x.lstrip('!') for text in expressions for x in text.split() if x not in ('|', '&')})
    rows = []
    for values in product(('', '!'), repeat=len(variables)):
        literals = {prefix + name for prefix, name in zip(values, variables, strict=True)}
        result = complete(rule, literals)
        rows.append(tuple(y[0] for y in result))
    # Hold output meanings fixed. A constant conflict flag is never used to exclude a record.
    decision, conflict = (canonical(t) for t in zip(*rows))
    return decision, conflict if len(conflict) > 1 else None


def functions(prompt):
    return {signatures(json.dumps(view['policy'], sort_keys=True)) for view in prompt['views']}


def pairs(directory, split):
    """Keep both members of every matched exercise together for filtering and sampling."""
    meta = read(directory / 'manifest.json')['splits'][split]
    for name, sha in meta['sha256'].items():
        if name not in {f'{split}.jsonl', f'{split}.index.jsonl'} or digest(directory / name) != sha:
            raise ValueError(f'Broken adaptation checksum {name}')
    units = defaultdict(list)
    with (directory / f'{split}.jsonl').open() as chat, (directory / f'{split}.index.jsonl').open() as index:
        for i, (line, tag) in enumerate(zip(chat, index, strict=True)):
            info = json.loads(tag)
            key = (info['task_id'], info['kind'], info.get('group', i))
            units[key].append((i, line, tag))
    if sum(map(len, units.values())) != meta['rows']:
        raise ValueError('Mismatched adaptation count')
    for (task, kind, _), unit in units.items():
        scopes, answers, gaps = set(), [], []
        for _, line, _ in unit:
            q, a = json.loads(line)['messages']
            prompt = json.loads(q['content'])
            answers.append(choice(json.loads(a['content'])))
            scopes.update(functions(prompt))
            gaps.append(any('?' in row.values() for v in prompt['views'] for row in
                            (v['features'] if isinstance(v['features'], list) else [v['features']])))
        if kind in ('feature_probe', 'context_scope'):
            if sorted(answers) != ['no', 'yes']:
                raise ValueError('Incomplete contrast pair')
        elif kind not in ('decision', 'conflict') or len(unit) != 1:
            raise ValueError('Unexpected training unit')
        yield (task, kind, tuple(sorted(answers)), tuple(sorted(gaps))), scopes, unit


def targets(questions, groups):
    found = Counter()
    for g in groups:
        for row in g['arms'][0]['decisions']:
            signature, = functions(json.loads(questions[row[0]][0]['content']))
            found[signature] += 1
    return found


def audit(units, targets):
    available = {func for _, fs, _ in units for func in fs}
    result = {'rows': sum(len(unit) for _, _, unit in units)}
    for k, kind in enumerate(('decision', 'conflict')):
        fs = {f[k] for f in available if f[k]}
        relevant = {f[k] for f in targets if f[k]}
        result[kind] = {'evaluation_functions': len(relevant), 'available_functions': len(fs),
                        'shared_functions': len(relevant & fs),
                        'shared_context_positions': sum(n for f, n in targets.items() if f[k] in fs),
                        'context_positions': sum(n for f, n in targets.items() if f[k])}
    return result


def select(units, targets, rng):
    forbidden = [{f[k] for f in targets if f[k]} for k in range(2)]
    strict = []
    pools = defaultdict(list)
    for item in units:
        stratum, fs, _ = item
        pools[stratum].append(item)
        if all(d not in forbidden[0] and c not in forbidden[1] for d, c in fs):
            strict.append(item)
    # A size- and label-matched sample from the same eligible domains. Sampling
    # is independent of whether a matching function is present in the question.
    quotas = Counter(s for s, _, _ in strict)
    control = [item for s, n in quotas.items() for item in rng.sample(pools[s], n)]
    return strict, control


def save_split(folder, split, units):
    if not units:
        raise ValueError(f'No eligible examples in {split}')
    folder.mkdir(parents=True, exist_ok=True)
    rows = sorted(row for _, _, unit in units for row in unit)
    files = folder / f'{split}.jsonl', folder / f'{split}.index.jsonl'
    for i, path in enumerate(files, 1):
        with path.open('x') as out:
            out.writelines(row[i] for row in rows)
    return {'rows': len(rows), 'sha256': {p.name: digest(p) for p in files},
            'counts': dict(Counter(json.loads(k)['kind'] for _, _, k in rows))}


def save_test(kit, directory, questions, groups, gold):
    ids = {key for g in groups for a in g['arms'] for key in
           [a['conflict'], a['direct'], *a['decisions'][0], *a['decisions'][1]]}
    directory.mkdir()
    variants, _ = order_variants({k: v for k, v in questions.items() if k in ids})
    for name, keep in [('questions', ids), ('answers', ids), ('order-questions', variants.keys())]:
        with (kit / f'{name}.jsonl').open() as inputs, (directory / f'{name}.jsonl').open('x') as out:
            for line in inputs:
                if json.loads(line)['id'] in keep:
                    out.write(line)
    write(directory / 'groups.json', groups)
    write(directory / 'manifest.json', {
        'questions': len(ids), 'blocks': len(groups), 'order_controls': len(variants),
        'source_kit_sha256': digest(kit / 'manifest.json'),
        'label_provenance': read(kit / 'manifest.json')['label_provenance'],
        'sha256': {p.name: digest(p) for p in sorted(directory.iterdir())}})
    if verify(directory)[1] != {k: gold[k] for k in ids}:
        raise ValueError('Test mapping does not match source')


def build(study, output, seed=2027, development_domain=None):
    if output.exists():
        raise FileExistsError(output)
    kit, adaptation = study / 'cdr-study', study / 'adaptation'
    questions, gold, grouped = verify(kit)
    if development_domain is not None:
        held = [g for g in grouped if g['partition'] == 'train' and g['domain'] == development_domain]
        if not held:
            raise ValueError('Choose a training domain for a development fold')
    else:
        held = [g for g in grouped if g['partition'] == 'test']
    domain_queries = {json.loads(questions[g['arms'][0]['direct']][0]['content'])['query'] for g in held}
    def eligible(split):
        for item in pairs(adaptation, split):
            user = json.loads(item[2][0][1])['messages'][0]
            if json.loads(user['content'])['query'] not in domain_queries:
                yield item
    target = targets(questions, held)
    train = list(eligible('train'))
    valid = list(eligible('validation'))
    rng = random.Random(seed)
    strict, control = select(train, target, rng)
    validation, _ = select(valid, target, rng)
    report = {'seed': seed, 'domains': sorted({g['domain'] for g in held}), 'blocks': len(held),
              'definition': 'Full policy truth tables modulo variable permutation and input complementation. '
                            'Check nonconstant conflict and decision separately, with output labels fixed.',
              'table_counts': [{'decision': d, 'conflict': c, 'occurrences': n} for (d, c), n in target.items()],
              'original_train': audit(train, target), 'strict': audit(strict, target),
              'matched': audit(control, target), 'validation': audit(validation, target)}
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / 'fold'
        for name, selected in [('strict', strict), ('matched', control)]:
            folder = stage / name
            splits = {s: save_split(folder, s, data) for s, data in [('train', selected), ('validation', validation)]}
            write(folder / 'manifest.json', {'seed': seed, 'condition': name, 'splits': splits,
                                              'source_sha256': digest(adaptation / 'manifest.json')})
            check(folder)
        save_test(kit, stage / 'test', questions, held, gold)
        write(stage / 'audit.json', report)
        stage.rename(output)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('study', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--seed', type=int, default=2027)
    parser.add_argument('--development-domain')
    print(json.dumps(build(**vars(parser.parse_args())), indent=2))
