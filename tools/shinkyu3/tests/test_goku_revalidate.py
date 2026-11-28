from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import goku_revalidate as R
import goku_common as C


class TestRevalidate(unittest.TestCase):
    def test_revised_fields_remain_with_their_own_problem(self):
        text = (
            '## 問題01\n### 語句の意味\n意味一\n### 語句の意味\n重複\n'
            '## 問題02\n### 語句の意味\n意味二\n### 学習者向け解説\n解説二\n'
        )
        first, second = (s for _, s in R.numbered(C.split_sections(text), '問題'))
        self.assertEqual(R.fields(first, 3)['語句の意味'], ['意味一', '重複'])
        self.assertEqual(R.fields(first, 3)['学習者向け解説'], [])
        self.assertEqual(R.fields(second, 3)['学習者向け解説'], ['解説二'])

    def test_recognizes_common_inflection_without_accepting_stem_alone(self):
        self.assertTrue(R.contains_form('二の足をふむ', '二の足をふんだ。'))
        self.assertTrue(R.contains_form('板につく', '板についてきた。'))
        self.assertFalse(R.contains_form('板につく', '板につないだ。'))

    def test_review_reference_requires_matching_key(self):
        with tempfile.TemporaryDirectory() as temp:
            doc = Path(temp) / '語句単独レビュー_No036.md'
            doc.write_text('- 検証キー：123456789abc\n', encoding='utf-8')
            self.assertEqual(R.reference_set(doc.name + ' 123456789abc', [doc])[0], doc)
            self.assertIsNone(R.reference_set(doc.name + ' abcdef123456', [doc])[0])

    def test_meaning_ruby_checks_report_kanji_and_grade(self):
        issues = []
        R.check_ruby(lambda *args: issues.append(args), '試す', '語句の意味', '語句', '慣用句', {'試': 4})
        self.assertEqual(issues[0][2], C.NG)
        self.assertEqual(issues[0][-3:], ('語句の意味', '試', '小4'))
        issues.clear()
        R.check_ruby(lambda *args: issues.append(args), '<ruby>試<rt>ため</rt></ruby>す', '語句の意味', '語句', '慣用句', {'試': 4})
        self.assertEqual(issues, [])
