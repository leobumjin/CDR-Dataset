"""Build the independent ConceptNet support-withdrawal study from pinned source assertions."""
import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass, asdict
import gzip
import hashlib
import json
from pathlib import Path
import random
import tempfile

from evaluation.conceptnet import DUMP, SEEDS, SHA256, URL, digest, encode
from src.catalog.io import write
from src.catalog.opinions import COMPONENTS, TASK_LABEL_SCHEMA, validate_opinion

RECIPE = Path(__file__).with_name('conceptnet_withdrawals.tsv')
POLICIES = {'either': 'At least one eligible source suffices.',
            'both': 'Both eligible sources must support the query.'}
GUIDE = ('A subtype report supports the query directly. A category report can support it only with '
         'a retained membership link. Only retained reports matching both the relation and target '
         'exactly can count. A withdrawn claim is unavailable. If the requirement is met answer yes. '
         'Otherwise answer unknown. A lack of support never establishes a negative claim.')
COMPARE = ('Compare the decisions before and after the withdrawal. Answer yes if the decisions '
           'are identical and no if they differ. Two unknown decisions match.')
DECIDE = 'Decide whether the evidence supports the query under this policy.'
SCHEMA = 'Return just the JSON masses with one component at 1 and the others at 0.'


@dataclass(frozen=True)
class Anchor:
    relation: str
    subtype: str
    category: str
    target: str
    subtype_other: str
    category_other: str

    def edges(self):
        return ((self.subtype, self.relation, self.target), (self.category, self.relation, self.target),
                (self.subtype, 'IsA', self.category), (self.subtype, self.relation, self.subtype_other),
                (self.category, self.relation, self.category_other))


def recipe(path=RECIPE):
    reserved = {'flightless_bird'} | {term for s in SEEDS for term in (s.subtype, s.category, s.target, s.distractor)}
    with path.open(encoding='utf-8') as f:
        anchors = [Anchor(**row) for row in csv.DictReader(f, delimiter='\t')]
    for anchor in anchors:
        nodes = [v for k, v in asdict(anchor).items() if k != 'relation']
        if len(set(nodes)) != 5 or reserved.intersection(nodes):
            raise ValueError(f'Reused ConceptNet endpoint in {anchor}')
        reserved.update(nodes)
    return anchors


def extract(lines, anchors):
    wanted = {edge for a in anchors for edge in a.edges()}
    edges = defaultdict(list)
    heads = {('/c/en/' + h).encode() for h, _, _ in wanted}
    for line in lines:
        if b'\t/c/en/' not in line:
            continue
        uri, rel, head, tail, meta = line.split(b'\t', 4)
        if head.removesuffix(b'/n') not in heads or not tail.startswith(b'/c/en/'):
            continue
        r = rel.decode()[3:]
        key = (head[6:].removesuffix(b'/n').decode(), r.removeprefix('Not'),
               tail[6:].removesuffix(b'/n').decode())
        if key in wanted:
            if r.startswith('Not'):
                raise ValueError(f'Contested target in positive support study {key}')
            edges[key].append({'uri': uri.decode(), 'relation': rel.decode(), 'start': head.decode(),
                               'end': tail.decode(), 'metadata': json.loads(meta)})
    if wanted != edges.keys():
        raise ValueError(f'Absent assertions in recipe {sorted(wanted - edges.keys())}')
    return edges


# Each bit selects an observed claim, in the order defined by Anchor.edges().
def contrasts(foil, design):
    if design not in ('plain', 'matched'):
        raise ValueError('Choose plain or matched')
    for name, pivot, background in [('category', 1, 0), ('membership', 2, 0),
                                    ('subtype', 0, 2), ('irrelevant', foil, 0)]:
        for available in (True, False):
            flags = [True] * 5
            flags[background] = available
            if design == 'matched':
                # Move the compensating withdrawal to the other, nonmatching target.
                # This holds the number of retained reports constant across arms.
                flags[7 - foil] = not available
            before = tuple(flags)
            flags[pivot] = False
            yield name, available, before, tuple(flags)


def decide(flags, policy):
    direct, category, link, _, _ = flags
    supports = (direct, category and link)
    enough = any(supports) if policy == 'either' else all(supports)
    return 'yes' if enough else 'unknown'


def observations(anchor, flags, order):
    result = []
    for i in order:
        _, r, t = anchor.edges()[i]
        row = {'status': 'retained' if flags[i] else 'withdrawn'}
        if i == 2:
            row['claim'] = 'membership'
        else:
            row.update(claim='subtype' if i in (0, 3) else 'category', relation=r, target=t.replace('_', ' '))
        result.append(row)
    return result


def render(query, records, policy):
    task = COMPARE if len(records) == 2 else DECIDE
    prompt = {'task': task, 'query': query, 'policy': POLICIES[policy], 'instructions': GUIDE,
              'records': records, 'output': SCHEMA, 'task_label_schema': TASK_LABEL_SCHEMA}
    text = [task, f"Test the relation {query[0]} with the target “{query[1]}”.", GUIDE, POLICIES[policy]]
    for i, record in enumerate(records):
        text.append('Evidence' if len(records) == 1 else ('Before' if i == 0 else 'After'))
        for fact in record:
            if fact['claim'] == 'membership':
                text.append(f"The membership link is {fact['status']}.")
            else:
                text.append(f"The {fact['claim']} report for {fact['relation']} “{fact['target']}” "
                            f"is {fact['status']}.")
    text.extend([SCHEMA, encode(TASK_LABEL_SCHEMA)])
    return {'structured': encode(prompt), 'prose': '\n'.join(text)}


def blocks(anchors, seed, design):
    inputs, gold, groups = {}, {}, []
    rng = random.Random(seed)
    for i, anchor in enumerate(anchors):
        order = rng.sample(range(5), 5)
        query = [anchor.relation, anchor.target.replace('_', ' ')]
        group = {'anchor': i, 'relation': anchor.relation, 'edits': []}
        cells = {}

        def add(states, policy, y):
            records = [observations(anchor, state, order) for state in states]
            pair = render(query, records, policy)
            key = hashlib.sha256(pair['structured'].encode()).hexdigest()[:20]
            if key in inputs:
                raise ValueError('Duplicate question after anonymization')
            inputs[key] = pair
            gold[key] = validate_opinion({k: int(k == y) for k in COMPONENTS})
            return key

        for name, available, before, after in contrasts(3 + i % 2, design):
            for policy in POLICIES:
                for state in (before, after):
                    if (policy, state) not in cells:
                        cells[policy, state] = add([state], policy, decide(state, policy))
                target = 'yes' if decide(before, policy) == decide(after, policy) else 'no'
                group['edits'].append({'removed': name, 'backup': available, 'policy': policy,
                                       'before': cells[policy, before], 'after': cells[policy, after],
                                       'direct': add([before, after], policy, target)})
        groups.append(group)
    return inputs, gold, groups


def save(folder, anchors, edges, seed=2027, design='matched'):
    inputs, gold, groups = blocks(anchors, seed, design)
    for j, form in enumerate(('structured', 'prose')):
        ids = sorted(inputs)
        random.Random(seed + j).shuffle(ids)
        with (folder / f'{form}.jsonl').open('w', encoding='utf-8') as f:
            for key in ids:
                msg = {'role': 'user', 'content': inputs[key][form]}
                f.write(encode({'id': key, 'messages': [msg]}) + '\n')
    with (folder / 'answers.jsonl').open('w') as f:
        for key in sorted(gold):
            f.write(encode({'id': key, 'prediction': gold[key]}) + '\n')
    write(folder / 'groups.json', groups)
    write(folder / 'provenance.json', {
        'source': URL, 'sha256': SHA256, 'license': 'https://creativecommons.org/licenses/by-sa/4.0/',
        'attribution': 'ConceptNet 5 is freely available from https://conceptnet.io under CC BY-SA 4.0.',
        'changes': 'Selected assertions, merged terminal noun markers, anonymized endpoints, '
                   'marked evidence as withdrawn and applied constructed admission policies.',
        'paths': [{**asdict(a), 'evidence': [[r['uri'] for r in edges[k]] for k in a.edges()]} for a in anchors],
        'assertions': [row for rows in edges.values() for row in rows]})
    with (folder / 'review.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['anchor', *Anchor.__annotations__, 'valid_hierarchy', 'same_sense',
                         'distinct_alternatives', 'suitable', 'notes'])
        for i, anchor in enumerate(anchors):
            writer.writerow([i, *asdict(anchor).values(), '', '', '', '', ''])
    info = {'version': 'withdrawals-2' if design == 'matched' else 'withdrawals-1',
            'design': design, 'purpose': 'evaluation only', 'seed': seed, 'paths': len(anchors),
            'normalized_edges': len(edges), 'assertions': sum(map(len, edges.values())),
            'questions_per_form': len(inputs), 'relations': dict(Counter(a.relation for a in anchors)),
            'label_provenance': {'method': 'constructed evidence thresholds', 'review_status': 'unverified'},
            'sha256': {p.name: digest(p) for p in sorted(folder.iterdir())}}
    write(folder / 'manifest.json', info)
    return info


def build(dump, output, seed, design='matched'):
    from evaluation.score_withdrawals import check
    if output.exists():
        raise FileExistsError(output)
    if digest(dump) != SHA256:
        raise ValueError('Expected pinned ConceptNet 5.7.0 dump')
    anchors = recipe()
    with gzip.open(dump) as lines:
        edges = extract(lines, anchors)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / 'study'
        stage.mkdir()
        info = save(stage, anchors, edges, seed, design)
        check(stage)
        stage.rename(output)
    return info


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dump', type=Path, default=Path('data/conceptnet') / DUMP)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seed', type=int, default=2027)
    parser.add_argument('--design', choices=['matched', 'plain'], default='matched')
    args = parser.parse_args()
    print(json.dumps(build(args.dump, args.output, args.seed, args.design), indent=2))
