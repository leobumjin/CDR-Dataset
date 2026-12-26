"""Recompute controlled chat targets using only the visible user messages."""
import argparse
from collections import Counter
from itertools import product
import hashlib
import json
from pathlib import Path


def active(expression, literals):
    return any(set(clause.strip().split(' & ')) <= literals for clause in expression.split(' | '))


def complete(rule, literals):
    """Return the decision and whether the two rules fire together."""
    if not active(rule['support'], literals):
        return 'no', 'no'
    if 'opposition' not in rule or not active(rule['opposition'], literals):
        return 'yes', 'no'
    return {'support': 'yes', 'opposition': 'no', 'tie': 'unknown'}[rule['priority']], 'yes'


def solve(prompt):
    names = prompt['feature_definitions'].keys()
    views = prompt['views']
    question = prompt['task']

    def worlds(record):
        if not record.keys() <= names or set(record.values()) - set('01?'):
            raise ValueError('Malformed feature record')
        for values in product(*['01' if record.get(k, '?') == '?' else record[k] for k in names]):
            facts = {k if v == '1' else '!' + k for k, v in zip(names, values)}
            if not any(active(condition, facts) for condition in prompt['forbidden_combinations']):
                yield facts

    def decision(view, record, column=0):
        if record.keys() != names:
            raise ValueError('Incomplete record')
        possible = {complete(view['policy'], facts)[column] for facts in worlds(record)}
        if not possible:
            raise ValueError('Inadmissible record')
        return possible.pop() if len(possible) == 1 else 'unknown'

    if question.startswith(('Decide the query.', 'Before applying priority,')):
        view, = views
        return decision(view, view['features'], int(question.startswith('Before')))
    if question.startswith('Compare the two records'):
        matches = []
        for view in views:
            left, right = view['features']
            matches.append(decision(view, left) == decision(view, right))
        return 'yes' if all(matches) else 'no'
    if 'identical decisions for every admissible' in question:
        first, second = views
        scope = list(worlds(prompt.get('fixed_features', {})))
        if len(scope) < 2:
            raise ValueError('Empty or singleton scope')
        return 'yes' if all(complete(first['policy'], w)[0] == complete(second['policy'], w)[0]
                            for w in scope) else 'no'
    raise ValueError('Unrecognized question')


def check(directory):
    directory = Path(directory)
    manifest = json.loads((directory / 'manifest.json').read_text())
    seen = set()
    results = {}
    for split, info in manifest['splits'].items():
        counts = Counter()
        path = directory / f'{split}.jsonl'
        if hashlib.sha256(path.read_bytes()).hexdigest() != info['sha256'][path.name]:
            raise ValueError(f'{split} checksum mismatch')
        with path.open() as file:
            for number, line in enumerate(file, 1):
                user, assistant = json.loads(line)['messages']
                digest = hashlib.sha256(user['content'].encode()).digest()
                if digest in seen:
                    raise ValueError(f'Duplicate prompt at {split} line {number}')
                seen.add(digest)
                answer = solve(json.loads(user['content']))
                expected = {k: int(k == answer) for k in ('yes', 'no', 'unknown')}
                if json.loads(assistant['content']) != expected:
                    raise ValueError(f'Incorrect target at {split} line {number}')
                counts[answer] += 1
        if sum(counts.values()) != info['rows']:
            raise ValueError(f'{split} count mismatch')
        results[split] = dict(counts)
    return {'checked': len(seen), 'answers': results}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    print(json.dumps(check(parser.parse_args().directory), indent=2))
