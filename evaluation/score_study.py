"""Score the matched CDR study from independent predictions keyed by question ID."""
import argparse
from collections import defaultdict
import copy
import hashlib
import json
from pathlib import Path

if __package__:
    from evaluation.check_controlled import solve
    from src.catalog.opinions import COMPONENTS, validate_opinion
else:  # Standalone copy in the study kit
    from check_controlled import solve
    from opinions import COMPONENTS, validate_opinion


def strict_object(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError(f'Duplicate key {k}')
        result[k] = v
    return result


def read(path):
    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=strict_object)


def keyed(path, field):
    result = {}
    with path.open(encoding='utf-8') as stream:
        for n, line in enumerate(stream, 1):
            row = json.loads(line, object_pairs_hook=strict_object)
            if not isinstance(row, dict) or set(row) != {'id', field} or not isinstance(row['id'], str):
                raise ValueError(f'Expected id and {field} in {path.name} line {n}')
            if row['id'] in result:
                raise ValueError(f'Duplicate ID at {path.name} line {n}')
            result[row['id']] = row[field]
    return result


def choice(opinion):
    validate_opinion(opinion)
    if 1 not in opinion.values():
        raise ValueError('Use a one-hot classification for the matched study')
    return max(opinion, key=opinion.get)


def order_variants(questions):
    """Change one irrelevant ordering at a time, leaving the two policies and all values intact."""
    variants, links = {}, {}
    for original, messages in questions.items():
        q = json.loads(messages[0]['content'])
        if not q['task'].startswith('Compare'):
            continue
        for kind in ('context_order', 'record_order'):
            alternate = copy.deepcopy(q)
            if kind == 'context_order':
                alternate['views'].reverse()
            else:
                for view in alternate['views']:
                    view['features'].reverse()
            content = json.dumps(alternate, separators=(',', ':'), ensure_ascii=False)
            key = hashlib.sha256(content.encode()).hexdigest()[:20]
            if key in variants or key in questions:
                raise ValueError('Repeated ordering control')
            variants[key] = [{'role': 'user', 'content': content}]
            links[key] = (original, kind)
    return variants, links


def baseline(messages, name):
    """These diagnostics consume only a single user message at a time."""
    user, = messages
    if user['role'] != 'user':
        raise ValueError('Only user inputs belong in a question')
    q = json.loads(user['content'])
    if name == 'support-only':
        for view in q['views']:
            view['policy'] = {'support': view['policy']['support']}
    elif name == 'mask-means-unknown':
        if q['task'].startswith('Decide') and '?' in q['views'][0]['features'].values():
            return 'unknown'
    elif name == 'always-equal':
        if q['task'].startswith('Compare'):
            return 'yes'
    elif name == 'first-view':
        q['views'] = q['views'][:1]
    elif name != 'reference':
        raise ValueError(f'Unknown baseline {name}')
    return solve(q)


def verify(directory):
    meta = read(directory / 'manifest.json')
    for filename, digest in meta['sha256'].items():
        path = directory / filename
        if path.parent != directory or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f'Checksum mismatch for {filename}')
    questions = keyed(directory / 'questions.jsonl', 'messages')
    gold = {k: choice(v) for k, v in keyed(directory / 'answers.jsonl', 'prediction').items()}
    groups = read(directory / 'groups.json')
    if len(questions) != meta['questions'] or len(groups) != meta['blocks'] or questions.keys() != gold.keys():
        raise ValueError('Mismatched questions, answers or block counts')
    seen = set()
    for group in groups:
        initial, direct = set(), set()
        for arm in group['arms']:
            before, after = arm['decisions']
            keys = [*before, *after, arm['direct'], arm['conflict']]
            if len(set(keys)) != 8 or seen.intersection(keys):
                raise ValueError('Repeated question in study groups')
            seen.update(keys)
            initial.update(gold[i] for i in before)
            direct.add(gold[arm['direct']])
            if gold[arm['direct']] != implied(arm, gold):
                raise ValueError('Direct label disagrees with the decisions')
        if len(initial) != 1 or direct != {'yes', 'no'} or len(group['arms']) != 2:
            raise ValueError('Expected a matched split and preservation with a common initial answer')
    if seen != gold.keys():
        raise ValueError('Unlinked questions')
    return questions, gold, groups


def implied(arm, labels):
    """The third value is the masked probe. Only the complete pair defines equivalence."""
    return 'yes' if all(labels[a] == labels[b] for a, b, _ in arm['decisions']) else 'no'


def measure(groups, gold, pred):
    values = defaultdict(list)
    errors = []
    for block in groups:
        direct, implied_hits, endpoints, masked, conflict = [], [], [], [], []
        for arm in block['arms']:
            key = arm['direct']
            relation = implied(arm, pred)
            direct.append(pred[key] == gold[key])
            implied_hits.append(relation == gold[key])
            endpoints.extend(pred[i] == gold[i] for row in arm['decisions'] for i in row[:2])
            masked.extend(pred[row[2]] == gold[row[2]] for row in arm['decisions'])
            k = arm['conflict']
            conflict.append(pred[k] == gold[k])
            values['direct_agrees_with_implied'].append(pred[key] == relation)
            values['agree_but_wrong'].append(pred[key] == relation != gold[key])
            values['direct_preserve' if gold[key] == 'yes' else 'direct_split'].append(direct[-1])
            if not direct[-1] or not implied_hits[-1]:
                errors.append({'id': key, 'expected': gold[key], 'direct': pred[key], 'implied': relation})
        for metric, hits in [('complete_decisions', endpoints), ('masked_decisions', masked),
                             ('conflict', conflict), ('direct', direct), ('implied', implied_hits)]:
            values[metric].extend(hits)
        values['direct_pair'].append(all(direct))
        values['implied_pair'].append(all(implied_hits))
        values['joint_exact'].append(all(direct + endpoints))
        values['all_sixteen'].append(all(direct + endpoints + masked + conflict))
    counts = {'agree_but_wrong', 'direct_agrees_with_implied'}
    return {key: {'count' if key in counts else 'correct': sum(items), 'total': len(items)}
            for key, items in values.items()}, errors


def guesses(inputs, path, strategy):
    if strategy:
        return {k: baseline(messages, strategy) for k, messages in inputs.items()}
    pred = {k: choice(v) for k, v in keyed(Path(path), 'prediction').items()}
    if pred.keys() != inputs.keys():
        raise ValueError(f'Prediction IDs differ. Missing {len(inputs.keys() - pred.keys())}, '
                         f'unexpected {len(pred.keys() - inputs.keys())}')
    return pred


def evaluate(directory, *, predictions=None, strategy=None, save=None, order_predictions=None):
    if bool(predictions) == bool(strategy):
        raise ValueError('Choose predictions or a baseline')
    if order_predictions and not predictions:
        raise ValueError('Order predictions require main predictions')
    questions, gold, groups = verify(Path(directory))
    pred = guesses(questions, predictions, strategy)
    if strategy == 'reference' and pred != gold:
        raise ValueError('Could not reconstruct every answer from the visible question')
    if save:
        with Path(save).open('x', encoding='utf-8') as out:
            for k, y in pred.items():
                row = {'id': k, 'prediction': {c: int(c == y) for c in COMPONENTS}}
                out.write(json.dumps(row) + '\n')
    metrics, errors = measure(groups, gold, pred)
    if strategy or order_predictions:
        variants, links = order_variants(questions)
        if variants != keyed(Path(directory) / 'order-questions.jsonl', 'messages'):
            raise ValueError('Order controls do not match the primary questions')
        alt = guesses(variants, order_predictions, strategy)
        effects = defaultdict(list)
        for key, (original, kind) in links.items():
            if strategy == 'reference' and alt[key] != gold[original]:
                raise ValueError('Ordering changed a reference decision')
            effects[kind].append((alt[key] != pred[original], alt[key] == pred[original] == gold[original]))
        for kind, comparisons in effects.items():
            flips, joint = zip(*comparisons)
            metrics[kind] = {'changed': sum(flips), 'both_correct': sum(joint), 'total': len(joint)}
    slices = {}
    for field in ('domain', 'partition', 'split_type', 'control_type'):
        slices[field] = {}
        for level in sorted({g[field] for g in groups}):
            subset = [g for g in groups if g[field] == level]
            slices[field][level] = measure(subset, gold, pred)[0]
    return {'system': strategy or 'predictions', 'metrics': metrics, 'slices': slices,
            'comparison_errors': errors, 'wrong_ids': sorted(k for k in gold if gold[k] != pred[k])}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, default=Path(__file__).resolve().parent)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--baseline', choices=['reference', 'support-only', 'first-view',
                                              'mask-means-unknown', 'always-equal'])
    mode.add_argument('--predictions', type=Path)
    parser.add_argument('--order-predictions', type=Path)
    parser.add_argument('--save-predictions', type=Path)
    parser.add_argument('--details', action='store_true')
    args = parser.parse_args()
    result = evaluate(args.directory, predictions=args.predictions, strategy=args.baseline,
                      save=args.save_predictions, order_predictions=args.order_predictions)
    print(json.dumps(result if args.details else result['metrics'], indent=2))
