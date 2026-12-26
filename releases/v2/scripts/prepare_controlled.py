"""Generate a local, immutable controlled source and anonymous training splits."""
import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
import random
import tempfile

from src.catalog.files import FileCatalog, safe_id
from src.catalog.io import write
from src.catalog.opinions import FEATURE_VALUE_SCHEMA
from src.catalog.sample_sources import write_run
from src.catalog.script_metadata import record_script
from .policy import FEATURES, OPINIONS, Policy
from .contrasts import compare, scoped_comparisons
from .training import encode, rows

SPLITS = {
    'train': ['bird', 'foods', 'garments', 'human', 'kitchenware', 'legal_case', 'mammal'],
    'validation': ['cars'],
    'test': ['plant', 'smartphones'],
}


def design(policy, ids, groups):
    # The ordered outcomes identify the exact scope of each partition.
    profiles = defaultdict(list)
    reasons = {}
    for x, row in policy.table.items():
        profiles[tuple(row[c].outcome for c in policy.contexts)].append(ids[x])
        reasons[ids[x]] = {c: row[c].reason for c in policy.contexts}
    panels = []
    for gap, (off, on) in policy.panels.items():
        panels.append({'feature': policy.names[gap.index('?')], 'false': ids[off],
                       'true': ids[on], 'masked': ids[gap],
                       'distinguishing_contexts': [c for c in policy.contexts if not policy.invariant(gap, c)]})
    return {
        **policy.context_partition(ids),
        'contexts': list(policy.contexts),
        'profiles': [{'outcomes': key, 'members': members} for key, members in profiles.items()],
        'reasons': reasons, 'panels': panels, 'comparisons': groups,
    }


def build(root, seed):
    catalog = FileCatalog(root, catalog_version='v2')
    split_for = {cid: split for split, classes in SPLITS.items() for cid in classes}
    if set(split_for) != set(catalog.classes) or len(split_for) != sum(map(len, SPLITS.values())):
        raise ValueError('Assign each group to exactly one split')
    samples, tasks, details = {}, {}, {}
    examples = {split: [] for split in SPLITS}
    for tid in catalog.tasks:
        p = Policy(catalog, tid)
        if p.cid in samples:
            raise ValueError('Controlled groups require exactly one policy each')
        rng = random.Random(f'{seed}/{tid}')
        # IDs are bookkeeping, independent of the order of enumeration.
        vectors = list(p.table)
        rng.shuffle(vectors)
        ids = {x: f'{p.cid}_s_{n:06d}' for n, x in enumerate(vectors, 1)}
        samples[p.cid] = {sid: {f['id']: FEATURES[v] for f, v in zip(p.features, x, strict=True)}
                          for x, sid in ids.items()}
        tasks[tid] = {sid: {c: OPINIONS[d.outcome] for c, d in p.table[x].items()} for x, sid in ids.items()}
        groups = compare(p, ids, rng)
        details[tid] = design(p, ids, groups)
        details[tid]['scopes'] = scoped_comparisons(p, details[tid], ids, rng)
        examples[split_for[p.cid]].extend(rows(p, ids, details[tid], rng))
    if samples.keys() != catalog.classes.keys():
        raise ValueError('Every feature group needs a policy')
    return samples, tasks, details, examples


def save_examples(directory, examples, seed):
    splits = {}
    seen = set()
    for split, entries in examples.items():
        random.Random(f'{seed}/{split}').shuffle(entries)
        counts = Counter()
        data_path = directory / f'{split}.jsonl'
        index_path = directory / f'{split}.index.jsonl'
        with data_path.open('w') as data, index_path.open('w') as index:
            for key, entry in entries:
                digest = hashlib.sha256(entry['messages'][0]['content'].encode()).digest()
                if digest in seen:
                    raise ValueError('Repeated input in controlled export')
                seen.add(digest)
                counts[key['kind']] += 1
                data.write(encode(entry) + '\n')
                index.write(encode(key) + '\n')
        splits[split] = {'groups': SPLITS[split], 'rows': len(entries), 'counts': dict(counts),
                         'sha256': {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                                    for path in (data_path, index_path)}}
    return splits


def generate(root, source_id, *, seed=2027, dry_run=False):
    root = Path(root)
    destination = root / 'runs/controlled' / safe_id(source_id)
    if not dry_run and (destination.exists() or (root / 'labels/generated' / source_id).exists()):
        raise ValueError('Source or export already exists. Choose a new source ID.')
    samples, tasks, details, examples = build(root, seed)
    script = 'releases/v2/shells/prepare_controlled.sh'
    summary = {
        'source': source_id, 'seed': seed,
        'samples': sum(map(len, samples.values())),
        'decisions': sum(len(row) for entries in tasks.values() for row in entries.values()),
        'panels': sum(len(v['panels']) for v in details.values()),
        'scope_groups': sum(len(v['scopes']) for v in details.values()),
        'matched_groups': sum(len(v['comparisons']) for v in details.values()),
    }
    if not dry_run:
        destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=None if dry_run else destination.parent) as tmp:
        staging = Path(tmp)
        summary['splits'] = save_examples(staging, examples, seed)
        if dry_run:
            return summary
        write(staging / 'manifest.json', summary)
        metadata = {
            'status': 'complete', 'purpose': 'controlled_policy', 'seed': seed,
            'provenance': {'method': 'constructed', 'script': script,
                           'selection': 'All admissible binary worlds and single gaps with two admissible completions.'},
            'label_provenance': {'method': 'rule_enumeration', 'review_status': 'unverified',
                                 'scope': 'Fictional policies only. Ties and indeterminate decisions receive full unknown.'},
            'feature_encoding': {**FEATURE_VALUE_SCHEMA, 'values': list(FEATURES.values())},
            'selection': {'class_counts': {cid: len(values) for cid, values in samples.items()}},
        }
        write_run(root, source_id, metadata, samples, tasks, extra={'design.json': details, 'summary.json': summary},
                  catalog_version='v2')
        staging.rename(destination)
    record_script(root, source_id, {'script': script, 'source': source_id, 'seed': seed,
                                    'count': summary['samples'], 'catalog_version': 'v2'})
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-id', default='v2_controlled')
    parser.add_argument('--seed', type=int, default=2027)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    result = generate(Path(__file__).resolve().parents[3], args.source_id, seed=args.seed, dry_run=args.dry_run)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
