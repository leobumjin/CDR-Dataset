"""Check evidence provenance, crossed interventions, lexical controls and independent ratings."""
import csv
from dataclasses import asdict
import json
from pathlib import Path
import tempfile
import unittest

from evaluation.review_withdrawals import FIELDS, ratings, review
from evaluation.reviewer_audit import graph_audit, project
from evaluation.score_withdrawals import check, parse
from evaluation.score_study import keyed
from evaluation.withdrawals import Anchor, extract, recipe, save


def lines(anchors):
    for a in anchors:
        for s, r, t in a.edges():
            yield f'/a/{s}/{r}/{t}\t/r/{r}\t/c/en/{s}/n\t/c/en/{t}\t{{"weight":1}}\n'.encode()


class WithdrawalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.anchors = [Anchor('HasA', 'example', 'category_one', 'seeds', 'core', 'sugar'),
                        Anchor('UsedFor', 'second_example', 'category_two', 'saving', 'buying', 'exchange')]
        self.edges = extract(lines(self.anchors), self.anchors)
        self.folder = self.root / 'data'
        self.folder.mkdir()
        self.info = save(self.folder, self.anchors, self.edges)

    def test_source_guards(self):
        anchors = recipe()
        self.assertEqual(len(anchors), 60)
        self.assertEqual(len({v for a in anchors for k, v in asdict(a).items() if k != 'relation'}), 300)
        with self.assertRaisesRegex(ValueError, 'Absent'):
            extract(list(lines(self.anchors))[1:], self.anchors)
        with self.assertRaisesRegex(ValueError, 'Contested'):
            extract([*lines(self.anchors), b'/a/bad\t/r/NotHasA\t/c/en/example\t/c/en/seeds\t{}'], self.anchors)

    def test_crossed_controls(self):
        groups = json.loads((self.folder / 'groups.json').read_text())
        questions = keyed(self.folder / 'structured.jsonl', 'messages')
        labels = keyed(self.folder / 'answers.jsonl', 'prediction')
        for g in groups:
            cells = {}
            for edit in g['edits']:
                direct = edit['direct']
                _, _, (a, b) = parse(questions[direct], 'structured')
                differences = [(x, y) for x, y in zip(a, b) if x != y]
                (before, after), = differences
                self.assertEqual((before['status'], after['status']), ('retained', 'withdrawn'))
                self.assertEqual(sum(x['status'] == 'retained' for x in a), 4)
                self.assertEqual(sum(x['status'] == 'retained' for x in b), 3)
                cells[edit['removed'], edit['policy'], edit['backup']] = labels[direct]['yes']
            for level in ('membership', 'category', 'subtype'):
                for backup in (False, True):
                    self.assertEqual(cells[level, 'either', backup], int(backup))
                    self.assertEqual(cells[level, 'both', backup], int(not backup))
            self.assertTrue(all(v for (k, _, _), v in cells.items() if k == 'irrelevant'))
        text = (self.folder / 'prose.jsonl').read_text()
        for term in ('category_one', 'category two', 'example', 'second example', 'assertions', '/c/en/'):
            self.assertNotIn(term, text)

    def test_lexical_control_and_scoring(self):
        ref = check(self.folder)
        self.assertEqual(ref['checked_per_form'], 72)
        for value in ref['lexical_audit'].values():
            self.assertEqual(value, {'identical_bags': 12, 'pairs': 12, 'questions': 24,
                                     'count_only_correct': 12, 'bag_oracle_correct': 12})
        with tempfile.TemporaryDirectory() as stage:
            save(Path(stage), self.anchors, self.edges, design='plain')
            self.assertEqual(check(Path(stage))['lexical_audit']['structured']['count_only_correct'], 24)
        self.assertEqual(check(self.folder, strategy='always-either')['systems']['always-either']
                         ['metrics']['joint_exact']['correct'], 0)
        answers = self.folder / 'answers.jsonl'
        self.assertEqual(check(self.folder, structured=answers, prose=answers)['format_audit']['both_correct'], 72)
        answers.write_text('')
        with self.assertRaisesRegex(ValueError, 'Checksum'):
            check(self.folder)

    def test_review_flags_and_no_auto_approval(self):
        forms = ratings(self.folder / 'review.csv')
        paths = [self.root / f'{n}.csv' for n in range(2)]
        for i, path in enumerate(paths):
            with path.open('w', newline='') as f:
                w = csv.DictWriter(f, fieldnames=list(forms['0']))
                w.writeheader()
                for row in forms.values():
                    row.update({k: 'yes' for k in FIELDS})
                    if i and row['anchor'] == '1':
                        row.update(valid_hierarchy='uncertain', notes='Scope unclear')
                    w.writerow(row)
        self.assertEqual(review(self.folder, *paths)['adjudicate'], [1])
        self.assertEqual(self.info['label_provenance']['review_status'], 'unverified')
        with self.assertRaises(ValueError):
            review(self.folder, paths[0], paths[0])

    def test_role_and_query_counterexamples(self):
        report, cases = graph_audit(self.folder)
        for form in ('structured', 'prose'):
            self.assertEqual(report[form]['correct'], 72)
            self.assertEqual(report[form]['metrics']['joint_exact'], {'correct': 6, 'total': 6})
        differences = [(r['policy'], r['SCL'], r['n']) for r in report['decision_table']
                       if r['supported'] != r['blind_supported']]
        self.assertEqual(differences, [('either', '100', 0)])
        self.assertEqual((len(cases), report['stress_individual_correct'], report['stress_pair_correct']),
                         (8, 8, 0))
        for case in cases:
            a, b = case['questions']
            self.assertNotEqual(*case['reference'])
            for form in ('structured', 'prose'):
                self.assertEqual(project(a[form], form), project(b[form], form))
            x, y = (json.loads(q['structured']) for q in (a, b))
            if case['change'].startswith('query'):
                self.assertEqual(x['records'], y['records'])
                self.assertNotEqual(x['query'], y['query'])
            else:
                self.assertEqual(x['query'], y['query'])
                self.assertNotEqual(x['records'], y['records'])
