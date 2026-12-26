"""Vary block selection and presentation on one frozen candidate pool, with no model calls."""
import argparse
from collections import Counter
import json
from pathlib import Path

from evaluation.score_study import baseline, measure, order_variants
from releases.v2.scripts.prepare_study import plan
from src.catalog.io import load
from src.catalog.sample_sources import SourceRun


def audit(root, source_id, seeds):
    source = SourceRun(root, source_id)
    design = load(source.directory / 'design.json')
    splits = load(source.directory / 'summary.json')['splits']
    partition = {cid: key for key, s in splits.items() for cid in s['groups']}
    counts = Counter()
    rows = []
    for seed in seeds:
        q, _ = plan(source, design, partition, seed)
        gold = {k: max(y, key=y.get) for k, y in q.answers.items()}
        variants, links = order_variants(q.inputs)
        counts.update((g['domain'], g['source_comparison']) for g in q.groups)
        row = {'seed': seed, 'blocks': len(q.groups), 'comparisons': 2 * len(q.groups)}
        for name in ['support-only', 'first-view']:
            pred = {k: baseline(m, name) for k, m in q.inputs.items()}
            metrics = measure(q.groups, gold, pred)[0]
            row[name] = {'direct_correct': metrics['direct']['correct'],
                         'joint_exact': metrics['joint_exact']['correct'],
                         'agree_but_wrong': metrics['agree_but_wrong']['count'],
                         'context_order_changes': sum(pred[k] != baseline(variants[alt], name)
                                                      for alt, (k, effect) in links.items()
                                                      if effect == 'context_order')}
        rows.append(row)
    return {'source': source_id, 'distinct_source_comparisons': len(counts),
            'reused_across_selections': sum(n > 1 for n in counts.values()), 'runs': rows}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-id', required=True)
    args = parser.parse_args()
    print(json.dumps(audit(Path(__file__).resolve().parents[1], args.source_id, range(10)), indent=2))
