"""Compare two independently completed CDR review forms against the local study key."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path

from evaluation.score_study import verify
from src.catalog.opinions import COMPONENTS


def ratings(path, template=False):
    with path.open(newline='', encoding='utf-8-sig') as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != ['id', 'answer', 'clear', 'comment']:
            raise ValueError('Use the four columns from the supplied review form')
        data = {}
        for i, row in enumerate(reader, 2):
            key = row['id']
            if not key or key in data or None in row or None in row.values():
                raise ValueError(f'Invalid or duplicate row {i} in {path.name}')
            if not template and (row['answer'] not in COMPONENTS or row['clear'] not in ('yes', 'no')
                                 or (row['clear'] == 'no' and not row['comment'].strip())):
                raise ValueError(f'Incomplete rating in {path.name} row {i}')
            data[key] = row
    return data


def audit(directory, first, second):
    if first.samefile(second):
        raise ValueError('Supply two separate completed forms')
    _, gold, _ = verify(directory / 'cdr-study')
    template = ratings(directory / 'blind-review/ratings.csv', template=True)
    a, b = ratings(first), ratings(second)
    if not template or not template.keys() <= gold.keys() or not a.keys() == b.keys() == template.keys():
        raise ValueError('Review forms must cover the same study items')
    left, right = [Counter(r['answer'] for r in values.values()) for values in (a, b)]
    n = len(a)
    agree = sum(a[k]['answer'] == b[k]['answer'] for k in a)
    chance = sum(left[c] * right[c] for c in COMPONENTS) / n**2
    return {'reviewed': n, 'agreements': agree,
            'cohen_kappa': (agree / n - chance) / (1 - chance) if chance < 1 else None,
            'matches_reference': [sum(v[k]['answer'] == gold[k] for k in v) for v in (a, b)],
            'adjudicate': [k for k in template if any(v[k]['clear'] == 'no' or v[k]['answer'] != gold[k]
                                                      for v in (a, b))]}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('directory', 'first', 'second'):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.directory, args.first, args.second), indent=2))
