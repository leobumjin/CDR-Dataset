"""Replay each visible rendering and score one prediction per ID, without inference."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re

from evaluation.score_study import choice, keyed, read
from src.catalog.opinions import TASK_LABEL_SCHEMA


def parse(messages, form):
    user, = messages
    if user['role'] != 'user':
        raise ValueError('Expected a single user question')
    if form == 'structured':
        q = json.loads(user['content'])
        query, policy, records, task = q['query'], q['policy'], q['records'], q['task']
        schema = q['task_label_schema']
    else:
        lines = user['content'].splitlines()
        task, policy, schema = lines[0], lines[3], json.loads(lines[-1])
        query = list(re.fullmatch('Test the relation (.+) with the target “(.+)”[.]', lines[1]).groups())
        records = []
        for line in lines[4:-2]:
            if line in ('Before', 'After', 'Evidence'):
                records.append([])
            elif line.startswith('The membership link is '):
                records[-1].append({'claim': 'membership', 'status': line.split()[-1].rstrip('.')})
            else:
                match = re.fullmatch('The (subtype|category) report for (.+) “(.+)” is (.+)[.]', line)
                if not match:
                    raise ValueError(f'Unrecognized evidence {line}')
                role, relation, target, state = match.groups()
                records[-1].append(dict(claim=role, relation=relation, target=target, status=state))
    if schema != TASK_LABEL_SCHEMA or len(records) != (2 if task.startswith('Compare') else 1):
        raise ValueError('Invalid task shape')
    if policy.startswith('Both eligible'):
        threshold = 2
    elif policy.startswith('At least one'):
        threshold = 1
    else:
        raise ValueError('Missing threshold')
    for record in records:
        if Counter(r['claim'] for r in record) != {'subtype': 2, 'category': 2, 'membership': 1}:
            raise ValueError('Malformed report')
        if any(r['status'] not in ('retained', 'withdrawn') for r in record):
            raise ValueError('Malformed evidence status')
    return query, threshold, records


def solve(question, strategy):
    query, threshold, records = question
    answers = []
    for record in records:
        active = [r for r in record if r['status'] == 'retained']
        eligible = {'subtype'}
        if any(r['claim'] == 'membership' for r in active) or strategy == 'ignore-link':
            eligible.add('category')
        matches = {r['claim'] for r in active if r['claim'] in eligible and
                   [r['relation'], r['target']] == query}
        requirement = 1 if strategy == 'always-either' else threshold
        answers.append('yes' if len(matches) >= requirement else 'unknown')
    if len(answers) == 1:
        return answers[0]
    return 'yes' if answers[0] == answers[1] else 'no'


def score(groups, gold, pred):
    stats = defaultdict(list)
    by_relation = defaultdict(list)
    shared_error = 0
    seen = set()
    for group in groups:
        panels = defaultdict(list)
        decisions = set()
        for edit in group['edits']:
            a, b, q = (edit[k] for k in ('before', 'after', 'direct'))
            decisions.update([a, b])
            if q in seen or gold[q] != ('yes' if gold[a] == gold[b] else 'no'):
                raise ValueError('Duplicate or inconsistent comparison')
            seen.add(q)
            direct = pred[q]
            implied = 'yes' if pred[a] == pred[b] else 'no'
            key = edit['removed']
            stats[key].append(direct == gold[q])
            if key != 'irrelevant':
                stats['direct'].append(direct == gold[q])
                stats['implied'].append(implied == gold[q])
                stats[edit['policy']].append(direct == gold[q])
                shared_error += int(direct == implied != gold[q])
                panels[key].append((direct == gold[q], pred[a] == gold[a] and pred[b] == gold[b]))
        if len(decisions) not in (16, 20) or decisions & seen or len(panels) != 3:
            raise ValueError('Missing decisions or overlapping paths')
        seen.update(decisions)
        stats['decision'].extend(pred[i] == gold[i] for i in decisions)
        path_pass = []
        for panel in panels.values():
            if len(panel) != 4:
                raise ValueError('Incomplete crossed intervention')
            stats['all_four_comparisons'].append(all(x for x, _ in panel))
            joint = all(x and y for x, y in panel)
            stats['joint_exact'].append(joint)
            path_pass.append(joint)
        stats['all_three_interventions'].append(all(path_pass))
        by_relation[group['relation']].append(all(path_pass))
    if seen != gold.keys():
        raise ValueError('Inputs not accounted for by any path')
    return {'metrics': {k: {'correct': sum(v), 'total': len(v)} for k, v in stats.items()},
            'agree_but_wrong': shared_error,
            'path_results_by_relation': {k: {'correct': sum(v), 'total': len(v)} for k, v in by_relation.items()}}


def lexical_audit(groups, forms, gold, require_matching):
    """Count collisions with opposite labels under a fixed order-free tokenization."""
    result = {}
    for form, questions in forms.items():
        tokens = defaultdict(Counter)
        pairs = collisions = shortcut = 0
        for group in groups:
            by_edit = defaultdict(list)
            for edit in group['edits']:
                if edit['removed'] == 'irrelevant':
                    continue
                key = edit['direct']
                # This shortcut reads the threshold and number of retained statements,
                # without accessing the target, levels, edited claim or answer key.
                _, threshold, records = parse(questions[key], form)
                all_active = all(r['status'] == 'retained' for r in records[0])
                shortcut += int(('yes' if all_active == (threshold == 1) else 'no') == gold[key])
                bag = tuple(sorted(re.findall(r'\w+|[^\w\s]', questions[key][0]['content'])))
                tokens[bag][gold[key]] += 1
                by_edit[edit['removed'], edit['policy']].append((bag, gold[key]))
            for pair in by_edit.values():
                (first, a), (second, b) = pair
                if {a, b} != {'yes', 'no'} or (require_matching and first != second):
                    raise ValueError('Broken opposite-label contrast')
                pairs += 1
                collisions += int(first == second)
        result[form] = {'pairs': pairs, 'identical_bags': collisions, 'questions': 2 * pairs,
                        'count_only_correct': shortcut,
                        'bag_oracle_correct': sum(max(c.values()) for c in tokens.values())}
    return result


def check(folder, *, strategy='reference', structured=None, prose=None):
    folder = Path(folder)
    info = read(folder / 'manifest.json')
    for filename, digest in info['sha256'].items():
        path = folder / filename
        if path.parent != folder or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f'Checksum mismatch for {filename}')
    gold = {k: choice(v) for k, v in keyed(folder / 'answers.jsonl', 'prediction').items()}
    groups = read(folder / 'groups.json')
    forms = {name: keyed(folder / f'{name}.jsonl', 'messages') for name in ['prose', 'structured']}
    if len(gold) != info['questions_per_form'] or len(groups) != info['paths']:
        raise ValueError('Incorrect item counts')
    for data in forms.values():
        if gold.keys() != data.keys() or len({msg[0]['content'] for msg in data.values()}) != len(gold):
            raise ValueError('Repeated or missing prompt')
    replay = {}
    for key, expected in gold.items():
        q = parse(forms['structured'][key], 'structured')
        if q != parse(forms['prose'][key], 'prose') or solve(q, 'reference') != expected:
            raise ValueError(f'Failed cross-format replay for {key}')
        replay[key] = solve(q, strategy)
    supplied = {}
    for name, path in [('structured', structured), ('prose', prose)]:
        if path:
            supplied[name] = {k: choice(v) for k, v in keyed(Path(path), 'prediction').items()}
            if gold.keys() != supplied[name].keys():
                raise ValueError('Prediction ID mismatch')
    if supplied and strategy != 'reference':
        raise ValueError('Use either predictions or a baseline')
    result = {'checked_per_form': len(gold),
              'lexical_audit': lexical_audit(groups, forms, gold, info.get('design') == 'matched'),
              'systems': {name: score(groups, gold, pred)
              for name, pred in (supplied or {strategy: replay}).items()}}
    if len(supplied) == 2:
        a, b = supplied['structured'], supplied['prose']
        result['format_audit'] = {'changed': sum(a[k] != b[k] for k in gold),
                                  'both_correct': sum(a[k] == b[k] == gold[k] for k in gold),
                                  'total': len(gold)}
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--strategy', choices=['reference', 'ignore-link', 'always-either'], default='reference')
    parser.add_argument('--structured', type=Path)
    parser.add_argument('--prose', type=Path)
    args = parser.parse_args()
    print(json.dumps(check(**vars(args)), indent=2))
