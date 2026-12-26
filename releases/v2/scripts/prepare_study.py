"""Derive a matched evaluation and disjoint training data from one frozen controlled run."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import random
import shutil
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from evaluation.check_controlled import check
from evaluation.score_study import evaluate, order_variants
from src.catalog.io import load, write
from src.catalog.sample_sources import SourceRun, checksums
from .policy import FEATURES, OPINIONS, Policy
from .training import example, encode


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def linefile(path, rows):
    with path.open('x', encoding='utf-8') as stream:
        for row in rows:
            stream.write(encode(row) + '\n')


def candidates(policy, vectors, design):
    """Require an actual four-cell experiment, plus both admissible masks."""
    for number, g in enumerate(design['comparisons']):
        if g['probe'] is not None:
            continue
        start, end = g['contexts']
        if 'opposition' not in policy.rules[end]:
            continue  # Every conflict question needs two possible rules.
        arms = []
        pivot = policy.names.index(g['pivot'])
        for q in g['questions']:
            a, b = [vectors[sid] for sid in q['before']]
            gap = a[:pivot] + '?' + a[pivot + 1:]
            if q['before'] != q['after'] or policy.panels.get(gap) != (a, b):
                raise ValueError('Invalid pivot intervention in frozen design')
            arms.append((a, b, gap))
        diff = [name for name, a, b in zip(policy.names, arms[0][0], arms[1][0], strict=True) if a != b]
        if diff != [g['background_change']]:
            raise ValueError('The two controls must differ in one background feature')
        initial = {policy.table[v][start].outcome for arm in arms for v in arm}
        if len(initial) != 1:
            raise ValueError('The initial answer must match across all four records')
        final = [{policy.table[v][end].outcome for v in arm[:2]} for arm in arms]
        if list(map(len, final)) != [2, 1]:
            raise ValueError('The expanded scope must separate exactly one pair')
        yield {'source_comparison': number, 'arms': arms, 'contexts': (start, end),
               'pivot': g['pivot'], 'background': diff[0],
               'split_type': 'open' if 'unknown' in final[0] else 'yes_no',
               'control_type': 'stay' if initial == final[1] else 'move_together'}


def select(pool, rng):
    """Two splits of each type per domain. Prefer a mix of control behaviors when feasible."""
    rng.shuffle(pool)
    targets = [('open', 'move_together'), ('open', 'stay'), ('yes_no', 'move_together'), ('yes_no', 'stay')]
    choices = [sorted((b for b in pool if b['split_type'] == outcome),
                      key=lambda b: b['control_type'] != control) for outcome, control in targets]

    def search(picked, used):
        if len(picked) == len(choices):
            return picked
        for item in choices[len(picked)]:
            keys = {v for arm in item['arms'] for v in arm}
            if keys.isdisjoint(used):
                result = search(picked + [item], used | keys)
                if result:
                    return result
        return None

    selected = search([], set())
    if not selected:
        raise ValueError('No disjoint selection meets both split quotas')
    rng.shuffle(selected)
    return selected


class Questions:
    def __init__(self):
        self.inputs = {}
        self.answers = {}
        self.groups = []

    def add(self, policy, kind, facts, contexts, answer):
        user, _ = example(policy, kind, facts, contexts, OPINIONS[answer])['messages']
        # Keep the ID out of the message. Its only input is the visible question.
        key = hashlib.sha256(user['content'].encode()).hexdigest()[:20]
        if key in self.inputs:
            raise ValueError('Repeated visible input in study')
        self.inputs[key] = [user]
        self.answers[key] = OPINIONS[answer]
        return key

    def block(self, policy, item, split, rng):
        def record(x):
            return dict(zip(policy.names, x, strict=True))

        contexts = item['contexts']
        views = rng.sample(contexts, 2)
        sides = rng.sample([0, 1], 2)
        group = {**item, 'domain': policy.cid, 'partition': split, 'arms': []}
        for a, b, gap in item['arms']:
            cells = [[self.add(policy, 'decision', [record(v)], [c], policy.table[v][c].outcome)
                      for v in (a, b, gap)] for c in contexts]
            conflict = self.add(policy, 'conflict', [record(gap)], [contexts[1]],
                                policy.conflict(gap, contexts[1]))
            facts = [[record((a, b)[i]) for i in sides] for _ in views]
            match = all(policy.invariant(gap, c) for c in contexts)
            direct = self.add(policy, 'comparison', facts, views, 'yes' if match else 'no')
            group['arms'].append({'decisions': cells, 'conflict': conflict, 'direct': direct})
        rng.shuffle(group['arms'])
        self.groups.append(group)

    def save(self, directory, rng):
        ids = sorted(self.inputs)
        rng.shuffle(ids)
        linefile(directory / 'questions.jsonl', ({'id': k, 'messages': self.inputs[k]} for k in ids))
        linefile(directory / 'answers.jsonl', ({'id': k, 'prediction': self.answers[k]} for k in ids))
        write(directory / 'groups.json', self.groups)
        variants, _ = order_variants(self.inputs)
        ids = sorted(variants)
        rng.shuffle(ids)
        linefile(directory / 'order-questions.jsonl', ({'id': k, 'messages': variants[k]} for k in ids))
        return len(variants)


def plan(source, design, partitions, seed):
    questions = Questions()
    excluded = set()
    for tid in sorted(source.tasks):
        p = Policy(source.catalog, tid)
        vectors = {sid: ''.join(next(v for v, masses in FEATURES.items() if masses == record[f['id']])
                                for f in p.features) for sid, record in source.samples[p.cid].items()}
        if set(vectors.values()) != p.table.keys() or len(set(vectors.values())) != len(vectors):
            raise ValueError('Expected a complete, unique controlled enumeration')
        for sid, vector in vectors.items():
            expected = {c: OPINIONS[d.outcome] for c, d in p.table[vector].items()}
            if source.tasks[tid][sid] != expected:
                raise ValueError('Frozen labels do not match the selected policy')
        rng = random.Random(f'{seed}/{tid}')
        selected = select(list(candidates(p, vectors, design[tid])), rng)
        held = {v for b in selected for arm in b['arms'] for v in arm[:2]}
        excluded.update(sid for sid, x in vectors.items() if held.intersection(p.panels.get(x, (x,))))
        for b in selected:
            questions.block(p, b, partitions[p.cid], rng)
    return questions, excluded


def filter_training(export, split, info, excluded, design, directory, rng):
    """Withhold any touched complete world, including the resolutions of masked inputs."""
    for filename, checksum in info['sha256'].items():
        if digest(export / filename) != checksum:
            raise ValueError(f'Checksum mismatch in {split}')
    pools = defaultdict(lambda: defaultdict(list))
    paired = defaultdict(list)
    drops = Counter()
    with (export / f'{split}.jsonl').open() as chat, (export / f'{split}.index.jsonl').open() as index:
        for data, raw in zip(chat, index, strict=True):
            k = json.loads(raw)
            kind, tid = k['kind'], k['task_id']
            row = (json.loads(data), k)
            if kind in ('decision', 'conflict'):
                if k['sample_id'] in excluded:
                    drops['world_overlap'] += 1
                    continue
                label = json.loads(row[0]['messages'][1]['content'])
                pools[tid, kind, k['context']][max(label, key=label.get)].append(row)
            elif kind in ('feature_probe', 'context_scope'):
                group = design[tid]['comparisons'][k['group']]
                if any(sid in excluded for q in group['questions'] for side in ('before', 'after') for sid in q[side]):
                    drops['world_overlap'] += 1
                    continue
                paired[tid, k['group']].append(row)
            elif kind in ('policy_equivalence', 'restricted_equivalence'):
                drops['population_questions'] += 1
            else:
                raise ValueError(f'Unknown task {kind}')
    rows = []
    for pool in pools.values():
        n = min(len(pool[key]) for key in OPINIONS)
        for bucket in pool.values():
            rows.extend(rng.sample(bucket, n))
            drops['rebalance'] += len(bucket) - n
    for pair in paired.values():
        if len(pair) != 2 or {k['question'] for _, k in pair} != {0, 1}:
            raise ValueError('Incomplete matched pair')
        rows.extend(pair)
    if len(rows) + sum(drops.values()) != info['rows']:
        raise ValueError('Inconsistent row counts')
    rng.shuffle(rows)
    chat = directory / f'{split}.jsonl'
    index = directory / f'{split}.index.jsonl'
    linefile(chat, (r for r, _ in rows))
    linefile(index, (k for _, k in rows))
    return {'rows': len(rows), 'dropped': dict(drops), 'groups': info['groups'],
            'counts': dict(Counter(k['kind'] for _, k in rows)),
            'sha256': {f.name: digest(f) for f in (chat, index)}}


def blind_review(directory, questions, rng):
    """One decision, one mask, one conflict and one comparison per domain, without answer keys."""
    per_domain = defaultdict(list)
    for group in questions.groups:
        per_domain[group['domain']].append(group)
    items = []
    for groups in per_domain.values():
        choices = [rng.choice(g['arms']) for g in rng.sample(groups, 4)]
        items.extend([rng.choice(choices[0]['decisions'])[rng.randrange(2)], choices[1]['decisions'][1][2],
                      choices[2]['conflict'], choices[3]['direct']])
    rng.shuffle(items)
    directory.mkdir()
    with (directory / 'ratings.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['id', 'answer', 'clear', 'comment'])
        writer.writerows([k, '', '', ''] for k in items)
    lines = ['# Independent review of fictional CDR questions',
             'Read each question independently. Use the supplied rules, even if your factual expectations differ. '
             'The numeric prefix is for navigation. Match the key to ratings.csv. Leave the key unchanged.',
             'In answer, enter yes, no or unknown. In clear, enter yes or no. If the wording is ambiguous, '
             'give your best answer, mark no and describe the ambiguity in comment. Unknown is a decision under '
             'the rules. Use the clarity field separately. Do not consult a model, answer key or another reviewer.',
             'The form replaces the model JSON response. Supply no personal information.']
    for i, key in enumerate(items, 1):
        q = json.loads(questions.inputs[key][0]['content'])
        lines.extend([f'## {i}. `{key}`', '**' + q['query'] + '**', q['task'].split(' Return only the JSON')[0],
                      q['instructions'], q['feature_encoding'],
                      '\n'.join(f'- `{k}` — {v}' for k, v in q['feature_definitions'].items())])
        for condition in q['forbidden_combinations']:
            lines.append(f'Forbidden combination `{condition}`')
        for j, v in enumerate(q['views'], 1):
            lines.append(f"### Context {j} — {v['context']}")
            lines.extend(f'{name.capitalize()} rule `{expr}`' for name, expr in v['policy'].items())
            records = v['features'] if isinstance(v['features'], list) else [v['features']]
            for side, rec in enumerate(records, 1):
                lines.append(f'Record {side}  \n' + ' · '.join(f'`{k}={v}`' for k, v in rec.items()))
    (directory / 'questions.md').write_text('\n\n'.join(lines) + '\n', encoding='utf-8')


def archive(directory):
    with ZipFile(directory.with_suffix('.zip'), 'x') as out:
        for path in sorted(directory.iterdir()):
            info = ZipInfo(directory.name + '/' + path.name)
            out.writestr(info, path.read_bytes(), compress_type=ZIP_DEFLATED)


def build(root, source_id, output, seed=2027):
    root, output = Path(root), Path(output)
    if output.exists():
        raise FileExistsError(f'Choose a new output directory. Already exists at {output}')
    source = SourceRun(root, source_id)
    if source.meta.get('purpose') != 'controlled_policy' or source.meta['catalog_version'] != 'v2':
        raise ValueError('A controlled v2 source is required')
    export = root / 'runs/controlled' / source_id
    manifest = load(export / 'manifest.json')
    if manifest != load(source.directory / 'summary.json') or manifest['source'] != source_id:
        raise ValueError('The controlled export must match its frozen source')
    partitions = {cid: split for split, data in manifest['splits'].items() for cid in data['groups']}
    design = load(source.directory / 'design.json')
    questions, excluded = plan(source, design, partitions, seed)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / 'study'
        kit = stage / 'cdr-study'
        kit.mkdir(parents=True)
        controls = questions.save(kit, random.Random(seed))
        blind_review(stage / 'blind-review', questions, random.Random(seed))
        for name, local in [('evaluation/score_study.py', 'score.py'),
                            ('evaluation/check_controlled.py', 'check_controlled.py'),
                            ('src/catalog/opinions.py', 'opinions.py'),
                            ('docs/study_kit.md', 'README.md')]:
            shutil.copyfile(root / name, kit / local)
        meta = {
            'version': 'cdr-matched-pilot-1', 'source': source_id, 'seed': seed,
            'source_checksums': checksums(source.directory),
            'label_provenance': source.meta['label_provenance'],
            'blocks': len(questions.groups), 'questions': len(questions.inputs),
            'order_controls': controls,
            'domains': dict(Counter(g['domain'] for g in questions.groups)),
            'control_types': dict(Counter(g['control_type'] for g in questions.groups)),
            'sha256': {p.name: digest(p) for p in sorted(kit.iterdir())},
        }
        write(kit / 'manifest.json', meta)
        metrics = {name: evaluate(kit, strategy=name)['metrics'] for name in
                   ('reference', 'support-only', 'first-view', 'mask-means-unknown', 'always-equal')}
        write(stage / 'baselines.json', metrics)
        train = stage / 'adaptation'
        train.mkdir()
        splits = {split: filter_training(export, split, manifest['splits'][split], excluded,
                                         design, train, random.Random(f'{seed}/{split}'))
                  for split in ('train', 'validation')}
        write(train / 'manifest.json', {'source': source_id, 'seed': seed, 'splits': splits,
                                        'excluded_sample_ids': sorted(excluded)})
        check(train)
        for folder in (kit, stage / 'blind-review'):
            archive(folder)
        info = {'source': source_id, 'seed': seed, 'questions': meta['questions'], 'blocks': meta['blocks'],
                'order_controls': controls,
                'filtered_splits': {s: x['rows'] for s, x in splits.items()},
                'sha256': {p.name: digest(p) for p in sorted(stage.glob('*.zip'))}}
        write(stage / 'summary.json', info)
        # Leave the source, its original exports and all previous pilots untouched.
        stage.rename(output)
    return info


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-id', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seed', type=int, default=2027)
    args = parser.parse_args()
    print(json.dumps(build(Path(__file__).resolve().parents[3], args.source_id, args.output, args.seed), indent=2))
