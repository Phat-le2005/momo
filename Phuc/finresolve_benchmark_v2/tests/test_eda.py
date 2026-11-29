"""EDA must expose grouping/context shift and refuse corrupted source data."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from benchmark.eda import analyze,describe,split_exclusive
from benchmark.generate import generate


class EdaTests(unittest.TestCase):
    def test_split_identifier_detects_cross_split_reuse(self):
        self.assertTrue(split_exclusive([(199999,"development"),(199999,"development"),(600000,"locked_test")]))
        self.assertFalse(split_exclusive([(199999,"development"),(199999,"locked_test")]))

    def test_quantiles_use_linear_interpolation_and_define_empty(self):
        self.assertEqual(describe([]),{"n":0})
        values=describe([4,1,3,2])
        self.assertEqual((values['median'],values['p25'],values['p75']),(2.5,1.75,3.25))
        self.assertEqual(describe([7])['p75'],7)

    def test_small_generated_corpus_counts_groups_instead_of_arms(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp)/'corpus';generate(data,orders=40,cases=20)
            result=analyze(data)
            self.assertEqual(result['counts']['tasks'],20)
            self.assertEqual(result['counts']['root_groups'],10)
            self.assertEqual(sum(r['roots'] for r in result['amount_context_root_counts']),10)
            self.assertEqual(result['grouping']['root_pair_sizes'],{2:10})
            self.assertFalse(result['published_private_task_rows'])
            path=data/'public/tasks.jsonl';path.write_text(path.read_text(encoding='utf-8')+'\n',encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'integrity'):
                analyze(data)


if __name__=='__main__':unittest.main()
