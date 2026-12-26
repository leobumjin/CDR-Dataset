"""End-to-end checks of the matched study, blind packet and training exclusions."""
from collections import Counter
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from evaluation.check_controlled import check
from evaluation.review_study import audit, ratings
from evaluation.reviewer_audit import one_view, structure_audit
from evaluation.score_study import evaluate, order_variants, verify
from evaluation.structure import build as structure_fold, canonical, pairs, signatures
from releases.v2.scripts.prepare_controlled import generate
from releases.v2.scripts.prepare_study import build

ROOT = Path(__file__).resolve().parents[1]


def worlds(record):
    return {tuple(sorted((k, bit if v == '?' else v) for k, v in record.items())) for bit in '01'}


class StudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        shutil.copytree(ROOT / 'catalog/v2', cls.root / 'catalog/v2')
        for file in ['docs/study_kit.md', 'evaluation/score_study.py', 'evaluation/check_controlled.py',
                     'src/catalog/opinions.py']:
            (cls.root / file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / file, cls.root / file)
        generate(cls.root, 'study_source')
        cls.out = cls.root / 'pilot'
        cls.info = build(cls.root, 'study_source', cls.out)
        cls.kit = cls.out / 'cdr-study'
        cls.inputs, cls.gold, cls.groups = verify(cls.kit)

    def question(self, key):
        user, = self.inputs[key]
        self.assertEqual(user['role'], 'user')
        self.assertNotRegex(user['content'], r'sample_id|_s_\d{6}|source_comparison|split_type|background_change')
        return json.loads(user['content'])

    def test_design_and_no_overlap_even_after_completing_masks(self):
        self.assertEqual((len(self.inputs), len(self.groups)), (640, 40))
        self.assertEqual(set(Counter((g['domain'], g['split_type']) for g in self.groups).values()), {2})
        held = set()
        for group in self.groups:
            anchor = []
            comparisons = []
            for arm in group['arms']:
                by_context = []
                for row in arm['decisions']:
                    triplet = [self.question(k)['views'][0]['features'] for k in row]
                    self.assertEqual(worlds(triplet[0]) | worlds(triplet[1]), worlds(triplet[2]))
                    self.assertEqual([r[group['pivot']] for r in triplet], ['0', '1', '?'])
                    by_context.append(triplet)
                self.assertEqual(by_context[0], by_context[1])
                anchor.append(by_context[0][0])
                comparisons.append(self.question(arm['direct'])['views'])
                self.assertIn('opposition', self.question(arm['conflict'])['views'][0]['policy'])
                covered = worlds(by_context[0][2])
                self.assertTrue(held.isdisjoint(covered))
                held.update(covered)
            self.assertEqual([k for k in anchor[0] if anchor[0][k] != anchor[1][k]], [group['background']])
            for view, other in zip(*comparisons, strict=True):
                self.assertEqual(view['policy'], other['policy'])
                for a, b in zip(view['features'], other['features'], strict=True):
                    self.assertEqual([k for k in a if a[k] != b[k]], [group['background']])
        self.assertEqual(len(held), 160)
        files = self.out / 'adaptation'
        self.assertEqual(check(files)['checked'], sum(self.info['filtered_splits'].values()))
        for split in ['train', 'validation']:
            with (files / f'{split}.jsonl').open() as chat:
                for raw in chat:
                    prompt = json.loads(json.loads(raw)['messages'][0]['content'])
                    for view in prompt['views']:
                        record = view['features']
                        for r in record if isinstance(record, list) else [record]:
                            self.assertTrue(held.isdisjoint(worlds(r)))

    def test_score_distinguishes_consistency_from_correctness(self):
        ref = evaluate(self.kit, strategy='reference')['metrics']
        self.assertEqual(ref['all_sixteen'], {'correct': 40, 'total': 40})
        same = evaluate(self.kit, strategy='always-equal')['metrics']
        self.assertEqual(same['direct']['correct'], 40)
        self.assertEqual(same['direct_pair']['correct'], 0)
        self.assertEqual(same['implied_pair']['correct'], 40)
        weak = evaluate(self.kit, strategy='support-only')['metrics']
        self.assertEqual(weak['direct_agrees_with_implied']['count'], 80)
        self.assertGreater(weak['agree_but_wrong']['count'], 0)
        masked = evaluate(self.kit, strategy='mask-means-unknown')['metrics']
        self.assertEqual(masked['joint_exact']['correct'], 40)
        self.assertEqual(masked['all_sixteen']['correct'], 0)

    def test_order_controls_keep_meaning_and_separate_shortcuts(self):
        variants, links = order_variants(self.inputs)
        self.assertEqual(len(variants), 160)
        metrics = evaluate(self.kit, strategy='first-view')['metrics']
        self.assertEqual(metrics['context_order']['changed'], 40)
        self.assertEqual(metrics['record_order']['changed'], 0)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'orders.jsonl'
            with path.open('w') as stream:
                for key, (main, _) in links.items():
                    y = self.gold[main]
                    pred = {k: int(k == y) for k in ('yes', 'no', 'unknown')}
                    stream.write(json.dumps({'id': key, 'prediction': pred}) + '\n')
            result = evaluate(self.kit, predictions=self.kit / 'answers.jsonl', order_predictions=path)
            for kind in ('context_order', 'record_order'):
                self.assertEqual(result['metrics'][kind], {'changed': 0, 'both_correct': 80, 'total': 80})

    def test_offline_zip_and_reproducibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with ZipFile(self.out / 'cdr-study.zip') as z:
                z.extractall(root)
            result = subprocess.run([sys.executable, '-B', '-S', 'score.py', '--baseline', 'reference'],
                                    cwd=root / 'cdr-study', check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(result.stdout)['direct_pair']['correct'], 40)
            self.assertEqual(build(self.root, 'study_source', root / 'repeat'), self.info)
            with self.assertRaises(FileExistsError):
                build(self.root, 'study_source', self.out)
            (root / 'cdr-study/groups.json').write_text('[]')
            with self.assertRaisesRegex(ValueError, 'Checksum'):
                verify(root / 'cdr-study')

    def test_keyed_predictions_strict_and_order_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'predictions.jsonl'
            evaluate(self.kit, strategy='reference', save=p)
            lines = p.read_text().splitlines()
            p.write_text('\n'.join(reversed(lines)))
            self.assertEqual(evaluate(self.kit, predictions=p)['wrong_ids'], [])
            for invalid in [lines[:-1], lines + [lines[0]], [lines[0].replace('"id"', '"id":"x","id"')]]:
                p.write_text('\n'.join(invalid))
                with self.assertRaises(ValueError):
                    evaluate(self.kit, predictions=p)
            data = json.loads(lines[0])
            data['prediction'] = {'yes': 0.5, 'no': 0.5, 'unknown': 0}
            p.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'one-hot'):
                evaluate(self.kit, predictions=p)

    def test_function_equivalence_preserves_outputs_and_ignores_renaming(self):
        def key(expr):
            return signatures(json.dumps({'support': expr}))[0]
        self.assertEqual(key('a | b'), key('!z | z & x'))
        self.assertEqual(key('a & !b'), key('x & y'))
        self.assertEqual(key('x'), key('a & x | !a & x'))
        self.assertNotEqual(key('x | y'), key('x & y'))
        self.assertNotEqual(canonical('nyyn'), canonical('nnuy'))
        self.assertEqual(canonical('yyyy'), 'y')
        # Same number of positive assignments and all inputs essential, different functions.
        self.assertNotEqual(canonical('nyyyyyyn'), canonical('nyynyyyy'))

    def test_one_view_shortcut(self):
        report = one_view(self.inputs, self.gold, self.groups)
        self.assertEqual(report['selections']['combined'], 76)
        self.assertEqual(report['selections']['order_changes'], 6)
        self.assertEqual(report['combined_by_subset']['pivot_missing'], {'correct': 56, 'total': 56})
        self.assertEqual(report['combined_by_subset']['pivot_in_both'], {'correct': 20, 'total': 24})
        self.assertEqual(sum(report['masked_outcomes'].values()), 160)

    def test_matched_function_holdout(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'fold'
            audit = structure_fold(self.out, folder)
            self.assertEqual(audit['blocks'], 8)
            self.assertGreater(audit['original_train']['decision']['shared_functions'], 0)
            self.assertGreater(audit['matched']['decision']['shared_functions'], 0)
            for field in ('decision', 'conflict'):
                for name in ('strict', 'validation'):
                    self.assertEqual(audit[name][field]['shared_functions'], 0)
            self.assertEqual(Counter(s for s, _, _ in pairs(folder / 'strict', 'train')),
                             Counter(s for s, _, _ in pairs(folder / 'matched', 'train')))
            self.assertEqual((folder / 'strict/validation.jsonl').read_bytes(),
                             (folder / 'matched/validation.jsonl').read_bytes())
            self.assertEqual(evaluate(folder / 'test', strategy='reference')['metrics']['joint_exact'],
                             {'correct': 8, 'total': 8})
            review = structure_audit(self.out, folder)
            self.assertEqual(review['strict']['labels'], review['matched']['labels'])
            self.assertEqual(review['strict']['has_opposition'], 360)
            self.assertEqual(review['matched']['has_opposition'], 658)
            self.assertEqual(review['strict']['seen_component_uses'], 24)
            self.assertEqual(review['max_rows_per_arm_cumulative_matching']['literal_count'], 234)
            with self.assertRaises(ValueError):
                structure_fold(self.out, Path(tmp) / 'bad-fold', development_domain='plant')

    def test_blind_forms_and_disagreements(self):
        with ZipFile(self.out / 'blind-review.zip') as z:
            self.assertEqual(set(z.namelist()), {'blind-review/questions.md', 'blind-review/ratings.csv'})
        forms = ratings(self.out / 'blind-review/ratings.csv', template=True)
        self.assertEqual(len(forms), 40)
        self.assertTrue(all(not r['answer'] and not r['clear'] for r in forms.values()))
        with tempfile.TemporaryDirectory() as tmp:
            first, second = (Path(tmp) / f'{name}.csv' for name in ('a', 'b'))
            for p in (first, second):
                with p.open('w', newline='') as f:
                    writer = csv.writer(f)
                    writer.writerow(['id', 'answer', 'clear', 'comment'])
                    for i, k in enumerate(forms):
                        ans = self.gold[k]
                        if p == second and i == 0:
                            ans = 'no' if ans == 'yes' else 'yes'
                        writer.writerow([k, ans, 'no' if i == 1 else 'yes', 'review' if i == 1 else ''])
            results = audit(self.out, first, second)
            self.assertEqual(results['matches_reference'], [40, 39])
            self.assertEqual(results['agreements'], 39)
            self.assertEqual(results['adjudicate'], list(forms)[:2])
            with self.assertRaises(ValueError):
                audit(self.out, first, first)
