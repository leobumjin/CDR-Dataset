"""Replay anonymous ConceptNet prompts and score an optional aligned prediction file."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

from src.catalog.opinions import validate_opinion


def solve(question, *, fixed=False):
    """Compute from the visible pairs only. The baseline always prefers specific evidence."""
    relation, target = question['query']

    def signs(record, levels):
        facts = [pair for level in levels for pair in record.get(level, [])]
        pos = [relation, target] in facts
        neg = ['Not' + relation, target] in facts
        if 'specific' in levels and target == 'fly' and 'flightless trait' in question['instructions']:
            neg |= ['Trait', 'flightless'] in record.get('specific', [])
        return pos, neg

    def decide(record, context):
        for levels in context:
            pos, neg = signs(record, levels)
            if pos or neg:
                return 'unknown' if pos and neg else ('yes' if pos else 'no')
        return 'unknown'

    records = question['records']
    if question['task'].startswith('Do both signs'):
        return 'yes' if all(signs(records[0], ('category', 'specific'))) else 'no'
    contexts = [[['specific'], ['category']]] if fixed else question['contexts']
    decisions = [tuple(decide(row, c) for c in contexts) for row in records]
    if len(records) == 2:
        return 'yes' if decisions[0] == decisions[1] else 'no'
    return decisions[0][0]


def label(line):
    opinion = validate_opinion(json.loads(line))
    if 1 not in opinion.values():
        raise ValueError('This evaluation requires a one-hot classification')
    return max(opinion, key=opinion.get)


def check(directory, predictions=None):
    directory = Path(directory)
    info = json.loads((directory / 'manifest.json').read_text())
    for name, expected in info['sha256'].items():
        if hashlib.sha256((directory / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f'Checksum mismatch in {name}')
    inputs = (directory / 'questions.jsonl').read_text().splitlines()
    keys = (directory / 'index.jsonl').read_text().splitlines()
    gold = (directory / 'answers.jsonl').read_text().splitlines()
    guesses = Path(predictions).read_text().splitlines() if predictions else [None] * len(gold)
    if len(set(inputs)) != len(inputs) or len(inputs) != info['examples']:
        raise ValueError('Repeated prompt or incorrect count')

    hits = defaultdict(list)
    profiles = defaultdict(list)
    scopes = defaultdict(dict)
    decisions = {}
    for raw, key, target, guess in zip(inputs, keys, gold, guesses, strict=True):
        user, = json.loads(raw)['messages']
        q = json.loads(user['content'])
        answer = label(target)
        if user['role'] != 'user' or solve(q) != answer:
            raise ValueError('Cannot reproduce label from visible observations')
        predicted = label(guess) if predictions else solve(q, fixed=True)
        correct = predicted == answer
        row = json.loads(key)
        hits[row['kind']].append(correct)
        if row['kind'] == 'decision':
            profiles[row['views'][0]].append((answer, correct))
            decisions[row['views'][0], row['contexts'][0]] = (answer, predicted)
        if row['kind'] == 'context_scope':
            hits['scope_' + row['reason']].append(correct)
            scopes[tuple(row['views'])][tuple(row['contexts'])] = (answer, predicted)

    for rows in profiles.values():
        values, results = zip(*rows)
        hits['all_contexts'].append(all(results))
        if len(set(values)) > 1:
            hits['all_contexts_when_decision_changes'].append(all(results))
    comparisons = defaultdict(list)
    for (a, b), group in scopes.items():
        initial, first_guess = group['category_only',]
        for scope, (answer, direct) in group.items():
            expected = all(decisions[a, c][0] == decisions[b, c][0] for c in scope)
            if answer != ('yes' if expected else 'no'):
                raise ValueError('Scope key and component answers disagree')
            same = all(decisions[a, c][1] == decisions[b, c][1] for c in scope)
            implied = 'yes' if same else 'no'
            complete = all(decisions[v, c][0] == decisions[v, c][1] for v in (a, b) for c in scope)
            for name in ('all', 'one_context' if len(scope) == 1 else 'two_contexts'):
                comparisons[name].append((direct == answer, implied == answer, direct == implied,
                                          direct == implied != answer, direct == answer and complete))
            if len(scope) == 2:
                kind = 'split' if initial != answer else 'preserve'
                hits['both_correct_on_' + kind].append(initial == first_guess and direct == answer)
    fields = ('direct_correct', 'implied_correct', 'agreement', 'agree_but_wrong', 'direct_and_decisions_correct')
    audit = {name: {'total': len(rows), **dict(zip(fields, map(sum, zip(*rows)), strict=True))}
             for name, rows in comparisons.items()}
    return {'checked': len(inputs), 'predictions': str(predictions) if predictions else 'fixed specific_first',
            'comparison_audit': audit,
            'metrics': {name: {'correct': sum(values), 'total': len(values)}
                        for name, values in hits.items()}}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--predictions', type=Path)
    args = parser.parse_args()
    print(json.dumps(check(args.directory, args.predictions), indent=2))
