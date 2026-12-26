"""Summarize two independent ratings of the ConceptNet paths without modifying the fixture."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path

from evaluation.conceptnet import digest
from evaluation.withdrawals import Anchor

FIELDS = ('valid_hierarchy', 'same_sense', 'distinct_alternatives', 'suitable')


def ratings(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        rows = csv.DictReader(f)
        if rows.fieldnames != ['anchor', *Anchor.__annotations__, *FIELDS, 'notes']:
            raise ValueError('Use the original review form columns')
        result = {}
        for row in rows:
            key = row['anchor']
            if key in result or None in row or None in row.values():
                raise ValueError('Duplicate or malformed review row')
            result[key] = row
        return result


def review(directory, first, second):
    if first.samefile(second):
        raise ValueError('Supply separate review files')
    template = directory / 'review.csv'
    manifest = json.loads((directory / 'manifest.json').read_text())
    if digest(template) != manifest['sha256']['review.csv']:
        raise ValueError('The original form has changed')
    original, a, b = map(ratings, (template, first, second))
    if a.keys() != b.keys() or a.keys() != original.keys() or len(a) != manifest['paths']:
        raise ValueError('Every path needs two ratings')
    flags = []
    stats = {key: Counter() for key in FIELDS}
    for i, source in original.items():
        for row in (a[i], b[i]):
            if any(source[k] != row[k] for k in Anchor.__annotations__):
                raise ValueError(f'Changed path {i}')
            if any(row[k] not in ('yes', 'no', 'uncertain') for k in FIELDS):
                raise ValueError(f'Incomplete ratings for path {i}')
            if any(row[k] != 'yes' for k in FIELDS) and not row['notes'].strip():
                raise ValueError(f'Add a reason for flagging path {i}')
        for k in FIELDS:
            stats[k]['agreed'] += int(a[i][k] == b[i][k])
            stats[k]['both_yes'] += int(a[i][k] == b[i][k] == 'yes')
        if not all(a[i][k] == b[i][k] == 'yes' for k in FIELDS):
            flags.append(int(i))
    return {'paths': len(original), 'counts': stats, 'adjudicate': flags,
            'unflagged_paths': len(original) - len(flags)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('directory', 'first', 'second'):
        parser.add_argument(name, type=Path)
    print(json.dumps(review(**vars(parser.parse_args())), indent=2))
