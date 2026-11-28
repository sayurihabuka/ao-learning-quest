"""goku_validate.py / goku_compare.py / goku_status.py のテスト。
教材の内容・作問データは使わず、架空の語句と小さな架空の漢字表で作ったデータで確認する。

usage: python3 -I -m unittest discover -s tools/shinkyu3/tests
"""
import csv, io, json, os, shutil, sys, tempfile, unittest, contextlib
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import goku_common as C  # noqa
import goku_validate as V  # noqa
import goku_compare as K  # noqa
import goku_status as S  # noqa

# 架空の元データ（No.001・No.002）。「手が出る」を重複語句にする
ROWS = {
    1: [('一上一下', 'いちじょういっか', '四字熟語'), ('大小上下', 'だいしょうじょうげ', '四字熟語'),
        ('月夜に火', 'つきよにひ', 'ことわざ'), ('木に水', 'きにみず', 'ことわざ'),
        ('手が出る', 'てがでる', '慣用句'), ('口を出す', 'くちをだす', '慣用句')],
    2: [('上下左右', 'じょうげさゆう', '四字熟語'), ('一日一月', 'いちにちいちげつ', '四字熟語'),
        ('火に木', 'ひにき', 'ことわざ'), ('水に月', 'みずにつき', 'ことわざ'),
        ('手が出る', 'てがでる', '慣用句'), ('目を出す', 'めをだす', '慣用句')],
}
KANJI = '1\t一二三上下大小月火木水手口出正日左右目\n2\t方説明夜\n3\t意味使\n4\t選\n'  # テスト用の架空の配当
FORMATS = {1: ['A', 'B', 'A', 'A', 'A', 'B'], 2: ['B', 'A', 'A', 'A', 'B', 'A']}
ANSWERS = ['イ', 'ウ', 'ア', 'イ', 'ウ', 'ア']


def ruby_word(w, r, cat):
    return f'<ruby>{w}<rt>{r}</rt></ruby>' if cat == '四字熟語' else w


def build_md(author, no, formats=None, answers=None, edit=None, dup_other=None):
    formats = formats or FORMATS[no]
    answers = answers or ANSWERS
    rows = ROWS[no]
    a = formats.count('A')
    L = [f'# 語句作問_No{no:03d}', '', '## 基本情報', '', f'- 教材No.：{no:03d}', f'- 作問担当：{author}', '- 作問ルール：第2版',
         '- 作問指示テンプレート：第1版', '- 作成日：2026-11-27', f'- 元データファイル名：テスト_語句_ベーシック_{no:03d}.tsv',
         '- 対象語句数：6', '- 作成問題数：6', f'- A形式：{a}', f'- B形式：{6 - a}', '- 状態：レビュー前', '',
         '## 元データ確認', '', '| 元データ行番号 | 語句 | 読み | 分類 |', '|---:|---|---|---|']
    L += [f'| {i} | {w} | {r} | {c} |' for i, (w, r, c) in enumerate(rows, 1)]
    L += ['', '## 語句同士の関係性', '', '関係はない。', '', '## 出題形式の振り分け', '',
          '| 元データ行番号 | 語句 | 分類 | 出題形式 | 形式選定理由 |', '|---:|---|---|---|---|']
    L += [f'| {i} | {w} | {c} | {formats[i - 1]} | 理由{i} |' for i, (w, r, c) in enumerate(rows, 1)]
    for i, (w, r, c) in enumerate(rows, 1):
        f = formats[i - 1]
        rw = ruby_word(w, r, c)
        q = f'「{rw}」の' + ('意味として正しいものを' if f == 'A' else '使い方として正しいものを') + '<ruby>選<rt>えら</rt></ruby>びなさい。'
        ch = [f'{rw}の説明一', f'{rw}の説明二', f'{rw}の説明三'] if f == 'B' else ['説明一。', '説明二。', '説明三。']
        ans = answers[i - 1]
        L += ['', f'## 問題{i:02d}', '', f'- 教材No.：{no:03d}', f'- 元データ行番号：{i}', f'- 語句：{w}', f'- 読み：{r}',
              f'- 分類：{c}', f'- 出題形式：{f}', '', '### 問題文', '', q, '', '### 選択肢', '']
        L += [f'- {k}．{t}' for k, t in zip('アイウ', ch)]
        L += ['', '### 正解', '', ans, '', '### 学習者向け解説', '', f'「{rw}」の意味を説明します。正しい使い方です。', '',
              '### 選択肢の検証', '']
        L += [f'- {k}：{"正解" if k == ans else "誤答"}。理由{k}' for k in 'アイウ']
    L += ['', '## 重複語句の管理', '']
    if dup_other:
        L += ['- 語句：手が出る', f'- 今回の教材No.：{no:03d}', f'- 今回の出題形式：{formats[4]}', f'- もう一方の掲載No.：{dup_other[0]:03d}',
              f'- もう一方の出題形式：{dup_other[1]}', f'- もう一方の作問状況：{dup_other[2]}', '- 出題内容の違い：意味と使い方']
    else:
        L += ['該当なし']
    L += ['', '## 自己検証', '', '### 件数・構成', '', '- 対象語句数：6', '- 作成問題数：6', f'- A形式：{a}', f'- B形式：{6 - a}', '',
          '### 品質確認', '', '| 確認項目 | 結果 | 確認方法・備考 |', '|---|---|---|', '| 元データとの一致 | OK | 照合 |', '',
          '## 確認事項・改善提案', '', '### 元データの不備', '', 'なし', '', '### 作問上の確認事項', '', 'なし', '',
          '### 作問ルールの改善提案', '', 'なし', '']
    text = '\n'.join(L)
    return edit(text) if edit else text


class Env:
    def __init__(self):
        self.d = tempfile.mkdtemp()
        goku = os.path.join(self.d, 'anki', '語句')
        os.makedirs(goku)
        for no, rows in ROWS.items():
            with open(os.path.join(goku, f'テスト_語句_ベーシック_{no:03d}.tsv'), 'w', encoding='utf-8') as f:
                for w, r, c in rows:
                    f.write(f'【意味】{w}の意味。\t{w}<br>（{r}）<br>【例】{w}の例。<br>【仲間】なし\t小3 {c}\n')
        for a in ['甲', '乙']:
            os.makedirs(os.path.join(self.d, a))
        with open(os.path.join(self.d, 'kanji.tsv'), 'w', encoding='utf-8') as f:
            f.write(KANJI)
        self.cfg_path = os.path.join(self.d, 'cfg.json')
        json.dump(dict(anki_goku_dir='anki/語句', kanji_table='kanji.tsv', output_dir='out', compare_dir='cmp',
                       authors=[dict(name='甲', dir='甲'), dict(name='乙', dir='乙')],
                       approved_versions={'作問ルール': '第2版', '作問指示テンプレート': '第1版', '比較・採用ルール': '第1版'},
                       duplicate_policy={'手が出る': 'AB'}, leak_patterns=['甲', '乙', 'ChatGPT']),
                  open(self.cfg_path, 'w', encoding='utf-8'), ensure_ascii=False)
        self.cfg = C.load_config(self.cfg_path)

    def write(self, author, no, text):
        with open(os.path.join(self.d, author, f'語句作問_No{no:03d}.md'), 'w', encoding='utf-8') as f:
            f.write(text)

    def standard(self):
        self.write('甲', 1, build_md('甲', 1, dup_other=(2, 'B', '未作問')))
        self.write('乙', 1, build_md('乙', 1, formats=['B', 'A', 'A', 'A', 'B', 'A'], dup_other=(2, 'A', '未作問')))

    def validate(self, nos=(1,)):
        with contextlib.redirect_stdout(io.StringIO()):
            outs = V.run(self.cfg, list(nos), self.cfg['output_dir'])
        return {no: json.load(open(base + '.json', encoding='utf-8')) for no, base, _, _ in outs}

    def results(self, val, author, item_prefix=None, result=None):
        return [x for x in val['results'][author] if (item_prefix is None or x['item'].startswith(item_prefix))
                and (result is None or x['result'] == result)]

    def close(self):
        shutil.rmtree(self.d)


class TestValidate(unittest.TestCase):
    def setUp(self):
        self.e = Env()

    def tearDown(self):
        self.e.close()

    def test_valid_files_have_no_ng(self):
        self.e.standard()
        v = self.e.validate()[1]
        for a in ['甲', '乙']:
            self.assertEqual(self.e.results(v, a, result=C.NG), [], a)
            self.assertTrue(self.e.results(v, a, '意味の正確性', C.UNV_REVIEW))
            self.assertEqual(self.e.results(v, a, '出題構成')[0]['result'], C.OK)

    def test_test_file_is_excluded(self):
        self.e.standard()
        open(os.path.join(self.e.d, '甲', 'test_作問データ保存確認.md'), 'w').write('# test')
        files, skipped = C.find_problem_files(os.path.join(self.e.d, '甲'))
        self.assertEqual(list(files), [1])
        self.assertEqual(skipped, ['test_作問データ保存確認.md'])

    def test_composition_without_and_with_reason(self):
        bad = ['B', 'B', 'A', 'A', 'A', 'B']
        self.e.write('甲', 1, build_md('甲', 1, formats=bad, dup_other=(2, 'B', '未作問')))
        self.e.write('乙', 1, build_md('乙', 1, formats=bad, dup_other=(2, 'B', '未作問'),
                                       edit=lambda t: t.replace('### 作問上の確認事項\n\nなし', '### 作問上の確認事項\n\n#### 確認事項01\n\n- 対象問題：問題01\n- 問題点：構成の例外')))
        v = self.e.validate()[1]
        self.assertEqual(self.e.results(v, '甲', '出題構成')[0]['result'], C.NG)
        self.assertEqual(self.e.results(v, '乙', '出題構成')[0]['result'], C.CHECK)
        self.assertIn('例外理由かどうかは人が判断', self.e.results(v, '乙', '出題構成')[0]['detail'])
        note = self.e.results(v, '乙', '「作問上の確認事項」欄')[0]
        self.assertEqual(note['result'], C.CHECK)
        self.assertIn('問題や例外が存在することを意味しない', note['detail'])
        self.assertEqual(self.e.results(v, '甲', '「作問上の確認事項」欄')[0]['result'], C.OK)   # 「なし」はOK

    def test_answer_mismatch_and_choices(self):
        self.e.standard()
        t = build_md('甲', 1, dup_other=(2, 'B', '未作問'))
        t = t.replace('### 正解\n\nイ', '### 正解\n\nウ', 1)
        t = t.replace('- ウ．説明三。', '- ウ．説明一。', 1)
        self.e.write('甲', 1, t)
        v = self.e.validate()[1]
        self.assertTrue(self.e.results(v, '甲', '検証欄の「正解」', C.NG))
        self.assertTrue(self.e.results(v, '甲', '選択肢の完全一致', C.NG))

    def test_ruby_and_kanji_grade(self):
        self.e.standard()
        t = build_md('甲', 1, dup_other=(2, 'B', '未作問'))
        t = t.replace('<ruby>選<rt>えら</rt></ruby>びなさい', '選びなさい', 1)          # 小4の漢字にふりがながない
        t = t.replace('説明二。', '<ruby><ruby>説</ruby><rt>せつ</rt></ruby>明二。', 1)   # 入れ子
        t = t.replace('「<ruby>大小上下<rt>だいしょうじょうげ</rt></ruby>」の使い方', '「大小<ruby>上下<rt>じょうげ</rt></ruby>」の使い方', 1)
        self.e.write('甲', 1, t)
        v = self.e.validate()[1]
        self.assertTrue(any('選' in x['detail'] for x in self.e.results(v, '甲', '小4以上', C.NG)))
        self.assertTrue(self.e.results(v, '甲', 'rubyタグの構造', C.NG))
        self.assertTrue(self.e.results(v, '甲', '出題対象の四字熟語', C.NG))

    def test_explanation_checks_are_check_not_ng(self):
        self.e.standard()
        t = build_md('甲', 1, dup_other=(2, 'B', '未作問'))
        t = t.replace('正しい使い方です。', '一文。二文。三文。アが正解です。', 1)
        self.e.write('甲', 1, t)
        v = self.e.validate()[1]
        self.assertEqual(self.e.results(v, '甲', '学習者向け解説の文数')[0]['result'], C.CHECK)
        self.assertEqual(self.e.results(v, '甲', '学習者向け解説が選択肢記号')[0]['result'], C.CHECK)

    def test_exact_match_with_source(self):
        self.e.standard()
        t = build_md('甲', 1, dup_other=(2, 'B', '未作問')).replace('- 語句：木に水', '- 語句：木に 水', 1)
        self.e.write('甲', 1, t)
        v = self.e.validate()[1]
        self.assertTrue(self.e.results(v, '甲', '語句（元TSVと完全一致）', C.NG))

    def test_duplicate_policy(self):
        self.e.write('甲', 1, build_md('甲', 1, dup_other=(2, 'A', '未作問')))   # 今回A・もう一方A → 方針(AB)違反
        self.e.write('乙', 1, build_md('乙', 1, formats=['B', 'A', 'A', 'A', 'B', 'A'], dup_other=(2, 'A', '未作問')))
        v = self.e.validate()[1]
        self.assertTrue(self.e.results(v, '甲', '重複語句の管理', C.NG))
        self.assertTrue(self.e.results(v, '乙', '重複語句の管理', C.OK))   # 担当者間で割り当てが違ってもよい

    def test_duplicate_status_is_historical_but_format_must_match(self):
        self.e.standard()
        previous = self.e.validate()[1]
        self.e.write('甲', 2, build_md('甲', 2, dup_other=(1, 'A', '作問済み')))
        updated = self.e.validate()[1]
        self.assertNotEqual(previous['key'], updated['key'])
        self.assertTrue(self.e.results(updated, '甲', '重複語句の作問状況', C.CHECK))
        self.assertFalse(self.e.results(updated, '甲', '重複語句の管理', C.NG))
        self.e.write('甲', 2, build_md('甲', 2, formats=FORMATS[1], dup_other=(1, 'A', '作問済み')))
        self.assertTrue(self.e.results(self.e.validate()[1], '甲', '重複語句の管理', C.NG))

    def test_history_kept_when_inputs_change(self):
        self.e.standard()
        k1 = self.e.validate()[1]['key']
        k2 = self.e.validate()[1]['key']
        self.assertEqual(k1, k2)
        self.e.write('甲', 1, build_md('甲', 1, dup_other=(2, 'B', '未作問')).replace('理由ア', '理由アの修正'))
        k3 = self.e.validate()[1]['key']
        self.assertNotEqual(k1, k3)
        out = self.e.cfg['output_dir']
        self.assertTrue(os.path.exists(os.path.join(out, f'検証結果_No001_{k1}.json')))
        self.assertTrue(os.path.exists(os.path.join(out, f'検証結果_No001_{k3}.json')))
        rows = list(csv.reader(open(os.path.join(out, '検証履歴.csv'), encoding='utf-8-sig')))
        self.assertEqual([r[4] for r in rows[1:]], ['新規', '同一条件の再生成', '新規'])


class TestCompare(unittest.TestCase):
    def setUp(self):
        self.e = Env()

    def tearDown(self):
        self.e.close()

    def compare(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = K.run(self.e.cfg, [1], self.e.cfg['compare_dir'], self.e.cfg['output_dir'], self.e.cfg['output_dir'])
        return rc, out.getvalue()

    def test_compare_versions_mapping_and_anonymity(self):
        self.e.standard()
        rc, _ = self.compare()
        self.assertEqual(rc, 0)
        cmp_dir = self.e.cfg['compare_dir']
        text = open(os.path.join(cmp_dir, '語句比較_No001.md'), encoding='utf-8').read()
        self.assertNotIn('甲', text)
        self.assertNotIn('乙', text)
        self.assertNotIn('品質確認', text)              # 自己検証表は載せない
        self.assertIn('## 比較06', text)
        m1 = K.read_map(os.path.join(self.e.cfg['output_dir'], '匿名化対応表.csv'))
        rc, out = self.compare()                        # 同じ入力 → 新しい版は作らない
        self.assertIn('新しい版は作りません', out)
        self.e.write('乙', 1, build_md('乙', 1, formats=['B', 'A', 'A', 'A', 'B', 'A'], dup_other=(2, 'A', '未作問')).replace('理由イ', '理由イ改'))
        rc, _ = self.compare()
        self.assertTrue(os.path.exists(os.path.join(cmp_dir, '語句比較_No001_第2版.md')))
        self.assertTrue(os.path.exists(os.path.join(cmp_dir, '語句比較_No001.md')))
        m2 = K.read_map(os.path.join(self.e.cfg['output_dir'], '匿名化対応表.csv'))
        self.assertEqual(len(m2), 2)
        self.assertEqual((m2[0]['X'], m2[0]['Y']), (m2[1]['X'], m2[1]['Y']))   # 割り当ては固定
        self.assertEqual((m1[0]['X'], m1[0]['Y']), (m2[0]['X'], m2[0]['Y']))

    def test_single_review_requires_one_valid_draft(self):
        self.e.write('甲', 1, build_md('甲', 1, dup_other=(2, 'B', '未作問')))
        cfg = self.e.cfg
        review_dir, val_dir = cfg['compare_dir'], cfg['output_dir']
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(K.run_single(cfg, [1], review_dir, val_dir), 0)
        with open(os.path.join(review_dir, '語句単独レビュー_No001.md'), encoding='utf-8') as f:
            document = f.read()
        for label in ('現案採用', '改善採用', '再作問', '保留', '語句の意味', '学習者向け解説'):
            self.assertIn(label, document)
        for label in ('問題案X', '問題案Y', '甲', '乙'):
            self.assertNotIn(label, document)
        self.assertFalse(os.path.exists(os.path.join(val_dir, '匿名化対応表.csv')))
        self.e.standard()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(K.run_single(cfg, [1], review_dir, val_dir), 1)

    def test_leak_blocks_saving(self):
        self.e.standard()
        self.e.write('甲', 1, build_md('甲', 1, dup_other=(2, 'B', '未作問')).replace('正しい使い方です。', 'ChatGPTの説明です。', 1))
        rc, out = self.compare()
        self.assertEqual(rc, 2)
        self.assertFalse(os.path.exists(os.path.join(self.e.cfg['compare_dir'], '語句比較_No001.md')))
        self.assertIn('ChatGPT', out)

    def test_aa_policy_requires_a_without_other_adoption(self):
        self.e.cfg['duplicate_policy']['手が出る'] = 'AA'
        for author in ('甲', '乙'):
            self.e.write(author, 1, build_md(author, 1, dup_other=(2, 'A', '未作問')))

        rc, _ = self.compare()

        self.assertEqual(rc, 0)
        path = os.path.join(self.e.cfg['compare_dir'], '語句比較_No001.md')
        with open(path, encoding='utf-8') as f:
            text = f.read()
        self.assertIn('- もう一方の採用形式：未採用', text)
        self.assertIn('- 今回必要な出題形式：A\n', text)

    def test_ng_blocks_compare(self):
        self.e.standard()
        self.e.write('甲', 1, build_md('甲', 1, dup_other=(2, 'B', '未作問')).replace('### 正解\n\nイ', '### 正解\n\nエ', 1))
        rc, out = self.compare()
        self.assertEqual(rc, 1)
        self.assertIn('NGがある', out)


class TestStatus(unittest.TestCase):
    def test_init_tables(self):
        e = Env()
        try:
            e.standard()
            with contextlib.redirect_stdout(io.StringIO()):
                S.init(e.cfg, e.cfg['output_dir'])
            st = list(csv.DictReader(open(os.path.join(e.cfg['output_dir'], '状態管理表.csv'), encoding='utf-8-sig')))
            self.assertEqual(len(st), 12)
            self.assertEqual({r['レビュー状態'] for r in st}, {'未レビュー'})
            self.assertEqual({r['採用区分'] for r in st}, {'未決定'})
            self.assertEqual([r['作問状態_甲'] for r in st if r['教材No.'] == '002'], ['未作問'] * 6)
            dp = list(csv.DictReader(open(os.path.join(e.cfg['output_dir'], '重複語句管理表.csv'), encoding='utf-8-sig')))
            d2 = [r for r in dp if r['掲載No.'] == '002'][0]
            self.assertEqual((d2['甲_作問段階の割り当て'], d2['乙_作問段階の割り当て']), ('B', 'A'))
            with contextlib.redirect_stdout(io.StringIO()) as out:
                S.init(e.cfg, e.cfg['output_dir'])           # 既存の表は上書きしない
            self.assertIn('上書きしません', out.getvalue())
        finally:
            e.close()


if __name__ == '__main__':
    unittest.main()
