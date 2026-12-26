"""Offline adversarial checks of the three CDR research pilots. No model inference."""
import argparse
from collections import Counter, defaultdict
from itertools import product
import json
from pathlib import Path
import tempfile

from evaluation import score_withdrawals as withdrawal
from evaluation.check_controlled import solve
from evaluation.score_study import choice, keyed, read, verify
from evaluation.structure import audit, pairs, signatures, targets
from evaluation.withdrawals import render
from releases.v2.scripts.policy import Policy
from releases.v2.scripts.prepare_study import digest, plan
from src.catalog.io import load
from src.catalog.sample_sources import SourceRun


def project(text, form):
    """Keep the threshold and ordered (target string or None, retained) pairs only."""
    if form == 'structured':
        data = json.loads(text)
        policy = data['policy']
        rows = [[(r.get('target'), r['status'] == 'retained') for r in record] for record in data['records']]
    elif form == 'prose':
        lines = text.splitlines()
        policy = lines[3]
        rows = []
        for line in lines[4:-2]:
            if line in ('Before', 'After', 'Evidence'):
                rows.append([])
            else:
                target = line.split('“')[1].split('”')[0] if '“' in line else None
                rows[-1].append((target, line.endswith(' is retained.')))
    else:
        raise ValueError(form)
    if not policy.startswith(('Both eligible', 'At least one eligible')):
        raise ValueError(policy)
    return (3 if policy.startswith('Both') else 2), rows


def blind(threshold, rows):
    """Predict without a query, relation name, or distinction between the two report levels."""
    decisions = []
    for row in rows:
        counts = Counter(t for t, _ in row)
        n = sum(active for t, active in row if t is None or counts[t] > 1)
        decisions.append(n >= threshold)
    if len(decisions) == 1:
        return 'yes' if decisions[0] else 'unknown'
    a, b = decisions
    return 'yes' if a == b else 'no'


def state(query, record):
    active = {r['claim'] for r in record if r['status'] == 'retained'
              and (r['claim'] == 'membership' or [r['relation'], r['target']] == query)}
    return ''.join(str(int(key in active)) for key in ('subtype', 'category', 'membership'))


def contrasts(query, before, after):
    """Use an existing 111 -> 011 edit for query flips and swap matched roles with L off."""
    if [state(query, r) for r in [before, after]] != ['111', '011']:
        raise ValueError('Need the subtype withdrawal with an available backup')
    foil, = [r for r in before if r['status'] == 'withdrawn']
    other = [foil['relation'], foil['target']]
    for task, records, policy in [('decision', [before], 'either'), ('comparison', [before, after], 'both')]:
        yield 'query_' + task, [render(q, records, policy) for q in (query, other)]

    def set_bits(bits):
        def status(r):
            if r['claim'] == 'membership':
                return 'withdrawn'
            if [r['relation'], r['target']] != query:
                return 'retained'
            return 'retained' if bits[int(r['claim'] == 'category')] == '1' else 'withdrawn'
        return [dict(r, status=status(r)) for r in before]

    def swap_roles(record):
        swap = {'category': 'subtype', 'subtype': 'category'}
        return [dict(r, claim=swap[r['claim']]) if r.get('target') == query[1] else r for r in record]

    initial, final = set_bits('11'), set_bits('10')
    for task, records in [('decision', [final]), ('comparison', [initial, final])]:
        swapped = [swap_roles(r) for r in records]
        yield 'role_' + task, [render(query, version, 'either') for version in (records, swapped)]


def witness(kind, forms):
    """Certify each opposite-label collision under the exact, order-sensitive projection."""
    labels, inputs = [], []
    for variant in forms:
        decoded = [withdrawal.parse([{'role': 'user', 'content': text}], form) for form, text in variant.items()]
        if decoded[0] != decoded[1]:
            raise ValueError('Rendering mismatch')
        labels.append(withdrawal.solve(decoded[0], 'reference'))
        inputs.extend(project(text, form) for form, text in variant.items())
    if len(set(labels)) != 2 or not all(x == inputs[0] for x in inputs):
        raise ValueError(f'Invalid contrast for {kind}')
    return {'change': kind, 'reference': labels, 'blind': blind(*inputs[0]), 'questions': forms}


def graph_audit(directory):
    prior = withdrawal.check(directory)
    groups = read(directory / 'groups.json')
    gold = {k: choice(y) for k, y in keyed(directory / 'answers.jsonl', 'prediction').items()}
    result = {'paths': len(groups), 'previous_bag_audit': prior['lexical_audit']}
    for form in ('prose', 'structured'):
        messages = keyed(directory / f'{form}.jsonl', 'messages')
        answers = {k: blind(*project(m[0]['content'], form)) for k, m in messages.items()}
        result[form] = {'correct': sum(answers[k] == y for k, y in gold.items()), 'total': len(gold),
                        **withdrawal.score(groups, gold, answers)}
    # State coverage and counterexamples use the full structured question only after scoring.
    decoded = {k: withdrawal.parse(m, 'structured') for k, m in messages.items()}
    counts = Counter((threshold, state(q, records[0])) for q, threshold, records in decoded.values()
                     if len(records) == 1)
    table = []
    for bits in product((0, 1), repeat=3):
        s, c, link = bits
        code = ''.join(map(str, bits))
        for threshold, policy in enumerate(('either', 'both'), 1):
            reference = s + c * link >= threshold
            table.append({'SCL': code, 'policy': policy, 'n': counts[threshold, code],
                          'supported': reference, 'blind_supported': sum(bits) >= threshold + 1})
    result['decision_table'] = table
    cases = []
    for group in groups:
        edit, = [e for e in group['edits'] if e['removed'] == 'subtype' and e['backup'] and e['policy'] == 'both']
        query, _, records = decoded[edit['direct']]
        for kind, forms in contrasts(query, *records):
            cases.append({'anchor': group['anchor'], **witness(kind, forms)})
    result['stress_pairs'] = dict(Counter(c['change'] for c in cases))
    result['stress_individual_correct'] = sum(y == c['blind'] for c in cases for y in c['reference'])
    result['stress_pair_correct'] = sum(all(y == c['blind'] for y in c['reference']) for c in cases)
    return result, cases


def priority(view):
    a, b = view['features']
    pivot, = [x for x in a if a[x] != b[x]]
    p = view['policy']
    mentions = sum(pivot in p.get(key, '').replace('!', '').split() for key in ('support', 'opposition'))
    return mentions, int('opposition' in p)


def predict_one(q, strategy='combined'):
    """Select a policy from syntax alone, then evaluate exactly one view."""
    views = q['views'][::-1] if strategy == 'combined_reversed' else q['views']
    key = {'first': lambda v: 0, 'opposition': lambda v: priority(v)[1],
           'pivot': lambda v: priority(v)[0], 'combined': priority, 'combined_reversed': priority}[strategy]
    return solve({**q, 'views': [max(views, key=key)]})


def one_view(questions, gold, groups):
    """Read both rule texts. Symbolically execute only the selected view for each ablation."""
    hits = Counter()
    patterns = Counter()
    masked = Counter()
    strata = defaultdict(Counter)
    for group in groups:
        both_correct = True
        for arm in group['arms']:
            for i, j, m in arm['decisions']:
                cause = 'varying_completions' if gold[i] != gold[j] else 'fixed_tie'
                masked[cause if gold[m] == 'unknown' else gold[m]] += 1
            key = arm['direct']
            q = json.loads(questions[key][0]['content'])
            views = q['views']
            predictions = {k: predict_one(q, k) for k in
                           ('first', 'opposition', 'pivot', 'combined', 'combined_reversed')}
            for name, answer in predictions.items():
                hits[name] += answer == gold[key]
            a = predictions['combined']
            hits['order_changes'] += a != predictions['combined_reversed']
            both_correct &= a == gold[key]
            # Both are evaluated separately for reference coverage only.
            patterns['/'.join(solve({**q, 'views': [v]}) for v in views)] += 1
            stratum = 'pivot_in_both' if all(priority(v)[0] for v in views) else 'pivot_missing'
            for bucket in (stratum, group['partition']):
                strata[bucket]['total'] += 1
                strata[bucket]['correct'] += a == gold[key]
        hits['both_in_block'] += both_correct
    return {'blocks': len(groups), 'direct': sum(patterns.values()), 'per_view_relations': patterns,
            'selections': hits, 'combined_by_subset': dict(strata), 'masked_outcomes': masked}


def sensitivity(source):
    design = load(source.directory / 'design.json')
    splits = load(source.directory / 'summary.json')['splits']
    partition = {c: key for key, split in splits.items() for c in split['groups']}
    rows = []
    for seed in range(10):
        batch, _ = plan(source, design, partition, seed)
        labels = {k: choice(y) for k, y in batch.answers.items()}
        summary = one_view(batch.inputs, labels, batch.groups)
        rows.append({'seed': seed, 'n': summary['direct'], **summary['selections']})
    return rows


def context_scope(directory, source_id):
    """Apply the same fixed choice rule to the full, pre-pilot v2 export."""
    manifest = read(directory / 'manifest.json')
    if manifest['source'] != source_id:
        raise ValueError('Mismatched source')
    result = {}
    for split, meta in manifest['splits'].items():
        counts = Counter()
        data, index = (directory / f'{split}{suffix}' for suffix in ('.jsonl', '.index.jsonl'))
        for path in (data, index):
            if digest(path) != meta['sha256'][path.name]:
                raise ValueError(f'Checksum mismatch for {path}')
        with data.open() as rows, index.open() as tags:
            for row, tag in zip(rows, tags, strict=True):
                if json.loads(tag)['kind'] != 'context_scope':
                    continue
                user, label = json.loads(row)['messages']
                q = json.loads(user['content'])
                pred = predict_one(q)
                counts['correct'] += pred == choice(json.loads(label['content']))
                counts['pivot_missing'] += any(priority(v)[0] == 0 for v in q['views'])
                counts['total'] += 1
        if counts['total'] != meta['counts']['context_scope']:
            raise ValueError('Incorrect comparison count')
        result[split] = counts
    return result


def grid_capacity(source):
    """Count feasible one-bit pairs for a design where either view can change the answer."""
    domains = {}
    for task in source.tasks:
        p = Policy(source.catalog, task)
        # Distinct context descriptions with identical actions count only once.
        functions = {c: tuple(p.table[w][c].outcome for w in p.worlds) for c in p.contexts}
        sensitive = defaultdict(set)
        for gap in p.panels:
            sensitive[gap.index('?')].update(c for c in p.contexts if not p.invariant(gap, c))
        counts = Counter(pairs=len(p.panels), feasible=0)
        for gap in p.panels:
            active = sensitive[gap.index('?')]
            if all(len({functions[c] for c in active if p.invariant(gap, c) == equal}) >= 2
                   for equal in (True, False)):
                counts['feasible'] += 1
        domains[p.cid] = counts
    return domains


def prompts(unit):
    for _, line, _ in unit:
        user, _ = json.loads(line)['messages']
        yield json.loads(user['content'])


def components(q):
    for v in q['views']:
        for key in ('support', 'opposition'):
            if key in v['policy']:
                yield signatures(json.dumps({'support': v['policy'][key]}))[0]


def profile(v):
    p = v['policy']
    terms = [p[k] for k in ('support', 'opposition') if k in p]
    return ('opposition' in p, p.get('priority'), any('|' in t for t in terms),
            sum(len(t.split()[::2]) for t in terms))


def overlap_capacity(units, held):
    """Exact matching without replacement, comparing wholly unexposed to exposed units."""
    forbidden = [{f[i] for f in held if f[i]} for i in (0, 1)]
    counts = [Counter(), Counter()]
    for stratum, functions, unit in units:
        exposed = any(d in forbidden[0] or c in forbidden[1] for d, c in functions)
        profiles = [[profile(v) for v in q['views']] for q in prompts(unit)]
        for depth in range(5):
            detail = tuple(sorted(tuple(sorted(p[:depth] for p in row)) for row in profiles))
            counts[exposed][depth, stratum, detail] += len(unit)
    common = counts[0] & counts[1]
    return {key: sum(n for (d, _, _), n in common.items() if depth == d)
            for depth, key in enumerate(('base', 'opposition', 'priority', 'disjunction', 'literal_count'))}


def structure_audit(study, structure):
    questions, _, groups = verify(structure / 'test')
    held = targets(questions, groups)
    atoms = [s for g in groups for s in components(json.loads(questions[g['arms'][0]['direct']][0]['content']))]
    result = {'blocks': len(groups), 'domains': sorted({g['domain'] for g in groups}),
              'max_rows_per_arm_cumulative_matching': overlap_capacity(pairs(study / 'adaptation', 'train'), held)}
    sets = []
    for arm in ('strict', 'matched'):
        units = list(pairs(structure / arm, 'train'))
        rows = [q for _, _, unit in units for q in prompts(unit)]
        observed = {s for q in rows for s in components(q)}
        sets.append({json.dumps(q, sort_keys=True) for q in rows})
        result[arm] = {
            **audit(units, held),
            'labels': Counter(y for key, _, _ in units for y in key[2]),
            'has_opposition': sum(any('opposition' in v['policy'] for v in q['views']) for q in rows),
            'has_tie': sum(any(v['policy'].get('priority') == 'tie' for v in q['views']) for q in rows),
            'component_uses': len(atoms), 'seen_component_uses': sum(s in observed for s in atoms),
            'distinct_components': len(set(atoms)), 'seen_components': len(set(atoms) & observed)}
    result['shared_training_prompts'] = len(sets[0] & sets[1])
    return result


def run(study, graph, structure, output, source_id=None):
    if output.exists():
        raise FileExistsError(output)
    questions, gold, groups = verify(study / 'cdr-study')
    inputs = [study / 'cdr-study', study / 'adaptation', graph, *(structure / k for k in ('strict', 'matched', 'test'))]
    result = {'manifest_sha256': {str(p): digest(p / 'manifest.json') for p in inputs},
              'controlled': one_view(questions, gold, groups), 'structure': structure_audit(study, structure)}
    if source_id:
        if read(study / 'cdr-study' / 'manifest.json')['source'] != source_id:
            raise ValueError('Source differs from the pilot')
        root = Path(__file__).resolve().parents[1]
        source = SourceRun(root, source_id)
        export = root / 'runs' / 'controlled' / source_id
        result['manifest_sha256'][str(export.relative_to(root))] = digest(export / 'manifest.json')
        result['controlled']['reselection'] = sensitivity(source)
        result['controlled']['original_context_scope'] = context_scope(export, source_id)
        result['controlled']['grid_capacity'] = grid_capacity(source)
    result['withdrawal'], examples = graph_audit(graph)
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        folder = Path(tmp) / 'results'
        folder.mkdir()
        (folder / 'audit.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
        with (folder / 'counterexamples.jsonl').open('x', encoding='utf-8') as f:
            for example in examples:
                print(json.dumps(example, ensure_ascii=False), file=f)
        folder.rename(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study', type=Path, default=Path('runs/matched-pilot'))
    parser.add_argument('--graph', type=Path, default=Path('runs/withdrawals-matched'))
    parser.add_argument('--structure', type=Path, default=Path('runs/structure-pilot'))
    parser.add_argument('--source-id', help='Check the full controlled export, grid feasibility and ten seeds.')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    run(args.study, args.graph, args.structure, args.output, args.source_id)
