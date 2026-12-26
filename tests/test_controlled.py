"""Cross-check controlled labels, held-out groups, matched changes and export integrity."""
import hashlib
import itertools
import json
from collections import Counter
from pathlib import Path
import shutil
import tempfile
import unittest

from evaluation.check_controlled import check, complete
from releases.v2.scripts.policy import Policy, compile_condition
from releases.v2.scripts.prepare_controlled import generate
from src.catalog.files import FileCatalog
from src.catalog.io import load
from src.catalog.opinions import validate_opinion
from src.catalog.sample_sources import SourceRun

ROOT = Path(__file__).resolve().parents[1]


def differences(a, b):
    return [key for key in a if a[key] != b[key]]


class ControlledTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        shutil.copytree(ROOT / 'catalog/v2', cls.root / 'catalog/v2')
        cls.summary = generate(cls.root, 'test_policy')
        cls.export = cls.root / 'runs/controlled/test_policy'
        cls.source = SourceRun(cls.root, 'test_policy')
        cls.details = load(cls.source.directory / 'design.json')
        cls.policies = {tid: Policy(cls.source.catalog, tid) for tid in cls.source.tasks}

    def test_stability_and_coverage(self):
        v1 = FileCatalog(ROOT)
        v2 = self.source.catalog
        for key, value in v1.features.items():
            self.assertEqual(v2.features[key]['name'], value['name'])
        self.assertEqual(v2.stats(), {'classes': 10, 'features': 70, 'tasks': 10, 'contexts': 70})
        self.assertEqual(self.source.stats()['task_labels'], 32788)
        self.assertEqual(self.summary['panels'], 3604)
        self.assertEqual(self.summary, generate(self.root, 'test_policy', dry_run=True))
        with self.assertRaisesRegex(ValueError, 'already exists'):
            generate(self.root, 'test_policy')
        with self.assertRaises(ValueError):
            compile_condition('a | missing_feature', ['a'])
        with self.assertRaises(ValueError):
            compile_condition('a & !a', ['a'])

    def test_observation_and_conflict_are_distinct(self):
        p = self.policies['guilt']
        for vector, expected in [('1110?11', ['yes', 'unknown', 'no']),
                                 ('111011?', ['yes', 'no', 'unknown'])]:
            self.assertEqual([p.table[vector][c].outcome for c in
                              ('ordinary_situation', 'emergency_necessity', 'official_duties')], expected)
        self.assertEqual(p.table['1110?11']['emergency_necessity'].reason, 'decisive_gap')
        v = '1110011'
        cs = ['official_duties', 'contested_mandate', 'mandate_suspended']
        self.assertEqual([p.table[v][c].outcome for c in cs], ['no', 'unknown', 'yes'])
        self.assertEqual([p.conflict(v, c) for c in cs], ['yes'] * 3)
        self.assertEqual(p.table[v]['contested_mandate'].reason, 'conflict_tie')
        self.assertEqual(p.table['111001?']['contested_mandate'].reason, 'gap_and_conflict')
        self.assertEqual(p.table['111000?']['official_duties'].outcome, 'yes')
        self.assertNotIn('1000000', self.policies['running_roster'].worlds)
        self.assertNotIn('0001010', self.policies['flight_roster'].worlds)

    def test_all_cells_and_context_witnesses(self):
        for tid, p in self.policies.items():
            info = self.details[tid]
            for w in p.worlds:
                for c in p.contexts:
                    literals = {k if bit == '1' else '!' + k for k, bit in zip(p.names, w)}
                    gold = complete(p.rules[c], literals)
                    self.assertEqual((p.table[w][c].outcome, p.conflict(w, c)), gold)
            labels = self.source.tasks[tid]
            for item in info['panels']:
                entries = self.source.samples[p.cid]
                x, y, z = (item[k] for k in ('false', 'true', 'masked'))
                fid, = differences(entries[x], entries[y])
                self.assertEqual(differences(entries[x], entries[z]), [fid])
                self.assertEqual(entries[z][fid]['uncertain'], 1)
                for c in p.contexts:
                    changed = labels[x][c] != labels[y][c]
                    self.assertEqual(changed, c in item['distinguishing_contexts'])
                    self.assertEqual(labels[z][c], {'yes': 0, 'no': 0, 'unknown': 1} if changed else labels[x][c])
            for a, b in itertools.combinations(p.contexts, 2):
                same = all(row[a] == row[b] for row in labels.values())
                self.assertEqual(same, any(a in g and b in g for g in info['equivalent_contexts']))
            for item in info['counterexamples']:
                a, b = item['contexts']
                row = labels[item['sample_id']]
                self.assertNotEqual(row[a], row[b])
            for item in info['equal_decision_different_trace']:
                a, b = item['contexts']
                sid = item['sample_id']
                self.assertEqual(labels[sid][a], labels[sid][b])
                self.assertNotEqual(info['reasons'][sid][a], info['reasons'][sid][b])

    def test_matched_controls(self):
        for tid, p in self.policies.items():
            examples = self.source.samples[p.cid]
            labels = self.source.tasks[tid]
            names = {f['id']: f['name'] for f in p.features}
            for group in self.details[tid]['comparisons']:
                a, b = group['contexts']
                q1, q2 = group['questions']
                self.assertEqual({q1['target']['yes'], q2['target']['yes']}, {0, 1})
                for q in (q1, q2):
                    x, y = q['before']
                    u, v = q['after']
                    self.assertEqual(labels[x][a], labels[y][a])
                    self.assertEqual(labels[u][b] == labels[v][b], bool(q['target']['yes']))
                    self.assertEqual([names[k] for k in differences(examples[x], examples[y])], [group['pivot']])
                    for left, right in ((x, u), (y, v)):
                        self.assertEqual([names[k] for k in differences(examples[left], examples[right])],
                                         [group['probe']] if group['probe'] else [])
                for ref in ('before', 'after'):
                    for x, y in zip(q1[ref], q2[ref]):
                        self.assertEqual([names[k] for k in differences(examples[x], examples[y])],
                                         [group['background_change']])
            for group in self.details[tid]['scopes']:
                same, diff = group['questions']
                self.assertEqual(len(differences(same['restrict'], diff['restrict'])), 1)
                a, b = group['contexts']
                for q in group['questions']:
                    domain = [w for w in p.worlds if all(w[p.names.index(k)] == val
                              for k, val in q['restrict'].items())]
                    self.assertGreaterEqual(len(domain), 2)
                    self.assertEqual(all(p.table[w][a].outcome == p.table[w][b].outcome for w in domain),
                                     bool(q['target']['yes']))
                witness = labels[group['counterexample']]
                self.assertNotEqual(witness[a], witness[b])

    def test_every_export_target_follows_from_visible_input(self):
        self.assertEqual(check(self.export)['checked'], sum(x['rows'] for x in self.summary['splits'].values()))

    def test_export_is_anonymous_balanced_and_disjoint(self):
        seen_groups = set()
        for split, meta in self.summary['splits'].items():
            self.assertFalse(seen_groups.intersection(meta['groups']))
            seen_groups.update(meta['groups'])
            for name, sha in meta['sha256'].items():
                self.assertEqual(hashlib.sha256((self.export / name).read_bytes()).hexdigest(), sha)
            counts = Counter()
            distribution = {}
            with (self.export / f'{split}.jsonl').open() as data, (self.export / f'{split}.index.jsonl').open() as index:
                for entry, key in zip(map(json.loads, data), map(json.loads, index), strict=True):
                    question, answer = entry['messages']
                    self.assertEqual((question['role'], answer['role']), ('user', 'assistant'))
                    self.assertNotRegex(question['content'], r'_s_\d{6}|sample_id|group_id|original_identity|task_id|reason|counterexample')
                    label = validate_opinion(json.loads(answer['content']))
                    self.assertEqual(sorted(label.values()), [0, 0, 1])
                    self.assertIn(self.policies[key['task_id']].cid, meta['groups'])
                    counts[key['kind']] += 1
                    bucket = key['task_id'], key['kind'], key.get('context')
                    distribution.setdefault(bucket, Counter())[max(label, key=label.get)] += 1
            self.assertEqual(counts, meta['counts'])
            for (_, kind, _), dist in distribution.items():
                self.assertEqual(len(dist), 3 if kind in ('decision', 'conflict') else 2)
                self.assertEqual(len(set(dist.values())), 1)
        self.assertEqual(seen_groups, set(self.source.catalog.classes))
