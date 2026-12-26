"""Build a held-out, provenance-preserving ConceptNet probe from the pinned dump."""
import argparse
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
import gzip
import hashlib
from itertools import combinations
import json
from pathlib import Path
import tempfile

from src.catalog.io import write
from src.catalog.opinions import COMPONENTS, TASK_LABEL_SCHEMA, validate_opinion

DUMP = 'conceptnet-assertions-5.7.0.csv.gz'
URL = 'https://s3.amazonaws.com/conceptnet/downloads/2019/edges/' + DUMP
SHA256 = 'accd65fe94038584295574ddc26e1500c1919c8c4532bf771811cafd0948af7e'


@dataclass(frozen=True)
class Seed:
    subtype: str
    category: str
    relation: str
    target: str
    distractor: str
    bridge: bool = False


# These define lookup keys only. Discover both polarities from the source.
SEEDS = (
    Seed('goose', 'bird', 'CapableOf', 'fly', 'build_nest'),
    Seed('penguin', 'bird', 'CapableOf', 'fly', 'build_nest', bridge=True),
    Seed('insects', 'living_things', 'CapableOf', 'move', 'sense_environment'),
    Seed('vegetables', 'living_things', 'CapableOf', 'move', 'sense_environment'),
    Seed('water', 'liquid', 'HasProperty', 'clear', 'subject_to_law_of_gravity'),
    Seed('ice', 'water', 'HasProperty', 'solid', 'cold'),
    Seed('flame', 'fire', 'HasProperty', 'hot', 'destructive_to_biological_bodies'),
    Seed('shark', 'fish', 'CapableOf', 'swim', 'find_food'),
    Seed('tree', 'plant', 'CapableOf', 'grow', 'bloom'),
    Seed('car', 'vehicle', 'CapableOf', 'slow_down', 'travel'),
    Seed('calculator', 'computer', 'CapableOf', 'calculate', 'count'),
    Seed('tropical_fish', 'fish', 'HasProperty', 'colorful', 'shiny'),
    Seed('butter', 'food', 'HasProperty', 'edible', 'nourishing'),
    Seed('backhoe', 'machine', 'CapableOf', 'dig_hole', 'produce_noise'),
)

# Each policy is an ordered list of tiers. All signs in a tier have equal priority.
POLICIES = {
    'category_only': [['category']],
    'specific_only': [['specific']],
    'category_first': [['category'], ['specific']],
    'specific_first': [['specific'], ['category']],
    'equal_priority': [['category', 'specific']],
}
BRIDGE = 'For the fly query only, a flightless trait counts as specific evidence against flying.'
INSTRUCTIONS = (
    'Each record describes a subtype belonging to a category. Use only the supplied observations. '
    'Each pair lists a relation and a target. Match both exactly. A Not prefix marks opposition. '
    'For each context, use the first tier with matching evidence. A positive sign alone gives yes, '
    'a negative sign alone gives no. Both signs in that tier or no matching tier give unknown. '
    'Ignore unrelated targets. Return only JSON masses with one component at 1 and the others at 0.'
)
QUESTIONS = {
    'decision': 'Decide the query for this record in the given context.',
    'conflict': 'Do both signs occur for the query anywhere in this record before priority? Answer yes or no.',
    'context_scope': ('Do the two records give identical decisions in every listed context? '
                      'Two unknown decisions match. Answer yes or no.'),
}


def keys(seed):
    yield seed.subtype, 'IsA', seed.category
    for subject in (seed.category, seed.subtype):
        for prefix in ('', 'Not'):
            yield subject, prefix + seed.relation, seed.target
    yield seed.category, seed.relation, seed.distractor
    if seed.bridge:
        yield seed.subtype, 'IsA', 'flightless_bird'


def select(lines, seeds):
    """Trim a terminal noun marker only. Keep alternate source assertions as provenance."""
    wanted = {key for s in seeds for key in keys(s)}
    predicates = {('/r/' + r).encode() for _, r, _ in wanted}
    edges = defaultdict(list)
    for line in lines:
        if b'\t/c/en/' not in line:
            continue
        uri, relation, start, end, data = line.split(b'\t', 4)
        if relation not in predicates or not (start.startswith(b'/c/en/') and end.startswith(b'/c/en/')):
            continue
        key = (start[6:].removesuffix(b'/n').decode(), relation[3:].decode(),
               end[6:].removesuffix(b'/n').decode())
        if key in wanted:
            edges[key].append({'uri': uri.decode(), 'relation': relation.decode(), 'start': start.decode(),
                               'end': end.decode(), 'metadata': json.loads(data)})
    return dict(edges)


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def extract(path):
    if digest(path) != SHA256:
        raise ValueError('Expected the complete pinned ConceptNet 5.7.0 assertions dump')
    with gzip.open(path) as lines:
        return select(lines, SEEDS)


def evidence(seed, edges):
    """A feature is a tier, a relation and a target. Each has concrete supporting URIs."""
    link, *lookups = keys(seed)
    if link not in edges or seed.target == seed.distractor:
        raise ValueError(f'Invalid hierarchy or distractor for {seed}')
    observed = {}
    for edge in lookups:
        if edge not in edges:
            continue
        subject, relation, target = edge
        tier = 'category' if subject == seed.category else 'specific'
        if relation == 'IsA':
            if (seed.relation, seed.target) != ('CapableOf', 'fly'):
                raise ValueError('The lexical rule only applies to flying')
            relation, target = 'Trait', 'flightless'
        observed[tier, relation, target] = [row['uri'] for row in edges[edge]]
    required = {'category'} if seed.bridge else {'category', 'specific'}
    if not required <= {tier for tier, _, target in observed if target == seed.target}:
        raise ValueError(f'Missing target assertion for {seed}')
    if seed.bridge and ('specific', 'Trait', 'flightless') not in observed:
        raise ValueError('No source assertion for the flightless trait')
    if ('category', seed.relation, seed.distractor) not in observed:
        raise ValueError(f'Missing distractor for {seed}')
    return [row['uri'] for row in edges[link]], observed


def profile(query, features):
    signs = {'category': set(), 'specific': set()}
    for tier, relation, target in features:
        if (relation, target) == query:
            signs[tier].add('yes')
        elif (relation, target) == ('Not' + query[0], query[1]):
            signs[tier].add('no')
        elif (relation, target) == ('Trait', 'flightless') and query == ('CapableOf', 'fly'):
            signs['specific'].add('no')
    outcomes = {}
    for policy, tiers in POLICIES.items():
        for tier in tiers:
            active = set().union(*(signs[level] for level in tier))
            if active:
                if len(active) == 2:
                    outcomes[policy] = ('unknown', 'unresolved_conflict')
                else:
                    outcomes[policy] = (next(iter(active)), '+'.join(tier))
                break
        else:
            outcomes[policy] = ('unknown', 'no_eligible_evidence')
    return {'conflict': len(signs['category'] | signs['specific']) == 2, 'outcomes': outcomes}


def subsets(features):
    for n in range(len(features) + 1):
        yield from combinations(sorted(features), n)


def records(edges, seeds):
    """Collapse identical anonymous views while retaining every contributing graph path."""
    anchors, views = [], {}
    for seed in seeds:
        link, observed = evidence(seed, edges)
        query = (seed.relation, seed.target)
        anchor = {**asdict(seed), 'membership': link,
                  'evidence': [{'feature': f, 'uris': uris} for f, uris in observed.items()],
                  'views': []}
        for features in subsets(observed):
            key = query, features
            if key not in views:
                views[key] = {'number': len(views), 'query': query, 'features': features,
                              **profile(query, features)}
            view = views[key]
            anchor['views'].append(view['number'])
            if len(features) == len(observed):
                anchor['full_view'] = view['number']
        anchors.append(anchor)
    return anchors, list(views.values())


def comparisons(anchors, views):
    """Drop exactly one observed claim, or contrast complete sibling descriptions."""
    siblings = defaultdict(list)
    pairs = {}
    for anchor in anchors:
        full = views[anchor['full_view']]
        siblings[anchor['category'], full['query']].append(full)
        for n in anchor['views']:
            if len(full['features']) - len(views[n]['features']) != 1:
                continue
            edit, = set(full['features']) - set(views[n]['features'])
            kind = 'irrelevant' if edit[2] == anchor['distractor'] else 'withdrawal'
            pairs[full['number'], n] = kind
    for group in siblings.values():
        for left, right in combinations(group, 2):
            if left != right:
                pairs[left['number'], right['number']] = 'subtype'
    return pairs


def prompts(anchors, views):
    for v in views:
        for policy, (value, reason) in v['outcomes'].items():
            yield 'decision', [v], [policy], value, reason
        yield 'conflict', [v], [], 'yes' if v['conflict'] else 'no', 'before_priority'

    for (first, second), edit in comparisons(anchors, views).items():
        a, b = views[first], views[second]
        for scope in (['category_only'], ['specific_first'], ['category_only', 'specific_first'],
                      ['category_only', 'equal_priority'], ['category_only', 'specific_only']):
            match = all(a['outcomes'][c][0] == b['outcomes'][c][0] for c in scope)
            yield 'context_scope', [a, b], scope, 'yes' if match else 'no', edit


def prompt(kind, group, scope):
    relation, target = group[0]['query']
    records = []
    for view in group:
        record = defaultdict(list)
        for tier, r, t in view['features']:
            record[tier].append([r, t])
        records.append(dict(record))
    return {
        'task': QUESTIONS[kind],
        'instructions': INSTRUCTIONS + (' ' + BRIDGE if target == 'fly' else ''),
        'query': [relation, target],
        'records': records,
        'contexts': [POLICIES[c] for c in scope],
        'task_label_schema': TASK_LABEL_SCHEMA,
    }


def encode(data):
    return json.dumps(data, separators=(',', ':'), allow_nan=False)


def save(directory, edges, seeds=SEEDS):
    anchors, views = records(edges, seeds)
    sources = [row for group in edges.values() for row in group]
    write(directory / 'provenance.json', {
        'source': URL, 'sha256': SHA256,
        'attribution': 'ConceptNet 5 is freely available from https://conceptnet.io under CC BY-SA 4.0.',
        'license': 'https://creativecommons.org/licenses/by-sa/4.0/',
        'changes': 'Selected English assertions, merged terminal noun markers, hid concept identities, '
                   'varied visible evidence, applied CDR rules. See each assertion for its source and license.',
        'assertions': sources,
    })
    write(directory / 'profiles.json', {'anchors': anchors, 'views': views,
                                        'policies': POLICIES, 'lexical_rule': BRIDGE})
    seen = set()
    counts = defaultdict(Counter)
    with ((directory / 'questions.jsonl').open('w') as questions,
          (directory / 'answers.jsonl').open('w') as answers,
          (directory / 'index.jsonl').open('w') as index):
        for kind, group, scope, answer, reason in prompts(anchors, views):
            content = encode(prompt(kind, group, scope))
            if content in seen:
                raise ValueError('Repeated anonymous prompt')
            seen.add(content)
            counts[kind][answer] += 1
            masses = validate_opinion({c: int(c == answer) for c in COMPONENTS})
            questions.write(encode({'messages': [{'role': 'user', 'content': content}]}) + '\n')
            answers.write(encode(masses) + '\n')
            index.write(encode({'kind': kind, 'views': [v['number'] for v in group],
                                'contexts': scope, 'reason': reason}) + '\n')
    info = {
        'purpose': 'evaluation only', 'assertions': len(sources), 'anchors': len(anchors),
        'queries': len({v['query'] for v in views}), 'anonymous_views': len(views),
        'label_provenance': {'method': 'CDR priority rules on selected evidence', 'review_status': 'unverified'},
        'examples': len(seen), 'counts': counts,
        'sha256': {path.name: digest(path) for path in sorted(directory.iterdir())},
    }
    write(directory / 'manifest.json', info)
    return info


def generate(path, output):
    if output.exists():
        raise FileExistsError(f'Choose a new output directory. Already exists at {output}')
    edges = extract(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / 'probe'
        stage.mkdir()
        info = save(stage, edges)
        stage.rename(output)
    return info


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dump', type=Path, default=Path('data/conceptnet') / DUMP)
    parser.add_argument('--output', type=Path, default=Path('runs/conceptnet/pilot'))
    args = parser.parse_args()
    print(json.dumps(generate(args.dump, args.output), indent=2))
