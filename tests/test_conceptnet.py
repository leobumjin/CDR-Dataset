"""Portable graph fixtures for generation, masking and independent scoring."""
from pathlib import Path
import json
import tempfile
import unittest

from evaluation.check_conceptnet import check, label
from evaluation.conceptnet import Seed, comparisons, evidence, generate, profile, records, save, select

SEEDS = (
    Seed('goose', 'bird', 'CapableOf', 'fly', 'build_nest'),
    Seed('penguin', 'bird', 'CapableOf', 'fly', 'build_nest', bridge=True),
    Seed('ice', 'water', 'HasProperty', 'solid', 'cold'),
    Seed('water', 'liquid', 'HasProperty', 'clear', 'other'),
)
GRAPH = """
goose IsA bird
penguin/n IsA bird
penguin/n IsA flightless_bird/n
penguin/n/wn/example NotCapableOf fly
bird CapableOf fly
bird CapableOf build_nest
goose CapableOf fly
ice IsA water
water NotHasProperty solid
ice HasProperty solid
water HasProperty cold
water IsA liquid
liquid HasProperty clear
liquid HasProperty other
water HasProperty clear
water NotHasProperty clear
"""


def lines():
    for row in GRAPH.strip().splitlines():
        h, r, t = row.split()
        yield f'/a/{h}-{r}-{t}\t/r/{r}\t/c/en/{h}\t/c/en/{t}\t{{"weight":1}}\n'.encode()


class ConceptNetTests(unittest.TestCase):
    def setUp(self):
        self.edges = select(lines(), SEEDS)
        self.anchors, self.views = records(self.edges, SEEDS)

    def test_hierarchy_and_bridge_need_actual_edges(self):
        self.assertNotIn(('penguin', 'NotCapableOf', 'fly'), self.edges)
        self.assertEqual(len(self.edges), 15)
        del self.edges['penguin', 'IsA', 'flightless_bird']
        with self.assertRaisesRegex(ValueError, 'flightless'):
            evidence(SEEDS[1], self.edges)
        del self.edges['ice', 'HasProperty', 'solid']
        with self.assertRaisesRegex(ValueError, 'target assertion'):
            evidence(SEEDS[2], self.edges)

    def test_signs_and_unknown_reasons(self):
        goose, penguin, ice, water = [self.views[a['full_view']] for a in self.anchors]
        self.assertFalse(goose['conflict'])
        self.assertTrue(penguin['conflict'])
        self.assertEqual(penguin['outcomes']['category_only'][0], 'yes')
        self.assertEqual(penguin['outcomes']['specific_first'][0], 'no')
        self.assertEqual(ice['outcomes']['category_first'][0], 'no')
        self.assertEqual(ice['outcomes']['specific_first'][0], 'yes')
        self.assertEqual(ice['outcomes']['equal_priority'], ('unknown', 'unresolved_conflict'))
        self.assertEqual(water['outcomes']['specific_only'], ('unknown', 'unresolved_conflict'))
        missing = profile(('HasProperty', 'clear'), [('category', 'HasProperty', 'other')])
        self.assertEqual(missing['outcomes']['specific_only'], ('unknown', 'no_eligible_evidence'))
        self.assertFalse(missing['conflict'])

    def test_withheld_controls_and_merged_paths(self):
        self.assertEqual(len(set(self.anchors[0]['views']) & set(self.anchors[1]['views'])), 4)
        for (i, j), kind in comparisons(self.anchors, self.views).items():
            a, b = self.views[i], self.views[j]
            if kind == 'irrelevant':
                self.assertEqual(a['outcomes'], b['outcomes'])
            if kind == 'subtype':
                self.assertEqual(a['outcomes']['category_only'], b['outcomes']['category_only'])
                self.assertNotEqual(a['outcomes']['specific_first'], b['outcomes']['specific_first'])
            else:
                self.assertEqual(len(set(a['features']) ^ set(b['features'])), 1)

    def test_export_anonymity_scoring_and_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            info = save(root, self.edges, SEEDS)
            text = (root / 'questions.jsonl').read_text()
            self.assertEqual(len(set(text.splitlines())), info['examples'])
            for s in SEEDS:
                self.assertNotIn(s.subtype, text)
                self.assertNotIn(s.category, text)
            for word in ('/a/', 'subtype_id', 'weight', 'assistant', 'unresolved_conflict'):
                self.assertNotIn(word, text)
            self.assertEqual(check(root)['metrics']['both_correct_on_split']['correct'], 0)
            results = check(root, root / 'answers.jsonl')
            audit = results['comparison_audit']['all']
            self.assertEqual(audit['total'], audit['direct_and_decisions_correct'])
            self.assertEqual(audit['agree_but_wrong'], 0)
            self.assertGreater(check(root)['comparison_audit']['all']['agree_but_wrong'], 0)
            for value in results['metrics'].values():
                self.assertEqual(value['correct'], value['total'])
            with self.assertRaises(ValueError):
                label(json.dumps({'yes': 0.5, 'no': 0.5, 'unknown': 0}))
            with self.assertRaises(FileExistsError):
                generate(root / 'missing', root)
            with self.assertRaisesRegex(ValueError, 'pinned'):
                generate(root / 'answers.jsonl', root / 'invalid')
            self.assertFalse((root / 'invalid').exists())
            (root / 'answers.jsonl').write_text('')
            with self.assertRaisesRegex(ValueError, 'Checksum mismatch'):
                check(root)


if __name__ == '__main__':
    unittest.main()
