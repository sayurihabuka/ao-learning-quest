"""語句問題の作問データを機械的に検証する（元データ・作問データには書き込まない）。

usage: python3 -I goku_validate.py --config <設定JSON> --nos 1-5 [--out <出力先>]

- 出力先（既定は設定の output_dir）に、教材No.ごとの検証結果（.json・.md）を書く。
- ファイル名には「検証キー」（入力ファイル・検証条件・検証プログラムのハッシュ）を含める。
  入力と条件が同じなら同じファイル名になり、再生成（同じ内容の上書き）になる。
  作問データ・元TSV・配当表・設定・検証プログラムのどれかが変わると別のファイルになり、以前の結果は残る。
- 実行のたびに 検証履歴.csv に1行を追記する。
"""
import argparse, csv, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from goku_common import *  # noqa

VALIDATOR_VERSION = '1.1'
REQUIRED_L2 = ['基本情報', '元データ確認', '語句同士の関係性', '出題形式の振り分け'] + \
              [f'問題{q:02d}' for q in range(1, 7)] + ['重複語句の管理', '自己検証', '確認事項・改善提案']
PROBLEM_L3 = ['問題文', '選択肢', '正解', '学習者向け解説', '選択肢の検証']
STD_COMPOSITION = {'四字熟語': {'A': 1, 'B': 1}, 'ことわざ': {'A': 2, 'B': 0}, '慣用句': {'A': 1, 'B': 1}}
REVIEW_ONLY = ['意味の正確性', '用法の正確性', '正解の意味上の一意性', '誤答選択肢の妥当性', '同義語・類義語との混同',
               'B形式の例文の自然さ', '難易度', '直接的な矛盾だけで判断できる誤答', '学習者向け解説の教育的な妥当性',
               'ふりがなの読みの正確性', '小1〜3年の配当漢字の特殊な読み・難しい読みへのふりがな']
SENT_END = '。！？!?'


class Findings:
    def __init__(self, author, no):
        self.author, self.no, self.items = author, no, []

    def add(self, item, result, detail='', target='ファイル全体'):
        self.items.append(dict(author=self.author, no=self.no, target=target, item=item, result=result, detail=detail))


def program_hash():
    here = os.path.dirname(os.path.abspath(__file__))
    return sha256_bytes(b''.join(open(os.path.join(here, f), 'rb').read() for f in ['goku_common.py', 'goku_validate.py']))


# ------------------------------------------------------------------ 個別の検証

def check_file(f, info, cfg, expected_author):
    f.add('ファイル名', OK if info['no'] is not None else NG, info['file'])
    f.add('文字コード（UTF-8）', OK if info.get('utf8') else NG)
    if not info.get('utf8'):
        return False
    f.add('BOM', OK if not info['bom'] else CHECK, 'BOMあり' if info['bom'] else 'なし')
    f.add('改行コード（LF）', OK if not info['crlf'] else CHECK, f'CRLF {info["crlf"]}行' if info['crlf'] else 'LF')
    f.add('コードブロックの不使用（9-5）', OK if info['code_fence'] == 0 else NG, f'``` が{info["code_fence"]}個' if info['code_fence'] else '')
    hs = info['headings']
    l1 = [t for lv, t in hs if lv == 1]
    exp_title = f'語句作問_No{info["no"]:03d}' if info['no'] else None
    f.add('タイトル', OK if l1 == [exp_title] else NG, ' / '.join(l1))
    l2 = [t for lv, t in hs if lv == 2]
    missing = [t for t in REQUIRED_L2 if t not in l2]
    order_ok = [t for t in l2 if t in REQUIRED_L2] == [t for t in REQUIRED_L2 if t in l2]
    extra = [t for t in l2 if t not in REQUIRED_L2]
    f.add('必須見出し（##）', NG if missing else OK, '不足：' + '、'.join(missing) if missing else '')
    f.add('見出しの順序', OK if order_ok else NG)
    if extra:
        f.add('想定外の見出し（##）', CHECK, '、'.join(extra))
    for p in info['problems']:
        miss = [x for x in PROBLEM_L3 if p['fields'].get(x) is None]
        f.add('問題の見出し（###）', NG if miss else OK, '不足：' + '、'.join(miss) if miss else '', f'問題{p["num"]:02d}')
    return not missing


def check_meta(f, info, cfg, expected_author, src_no, probs_fmt):
    m = info['meta']
    no = info['no']
    req = ['教材No.', '作問担当', '作問ルール', '作問指示テンプレート', '作成日', '元データファイル名', '対象語句数', '作成問題数', 'A形式', 'B形式', '状態']
    miss = [k for k in req if k not in m]
    f.add('基本情報の必須項目', NG if miss else OK, '不足：' + '、'.join(miss) if miss else '', '基本情報')
    f.add('教材No.', OK if m.get('教材No.') == f'{no:03d}' else NG, m.get('教材No.', ''), '基本情報')
    f.add('作問担当', OK if m.get('作問担当') == expected_author else NG, '（作問担当名は比較資料に含めない）', '基本情報')
    av = cfg['approved_versions']
    for k in ['作問ルール', '作問指示テンプレート']:
        f.add(f'適用した{k}の版数', OK if m.get(k) == av.get(k) else NG, f'{m.get(k, "")}（承認版：{av.get(k)}）', '基本情報')
    f.add('作成日の形式', OK if re.fullmatch(r'\d{4}-\d{2}-\d{2}', m.get('作成日', '')) else CHECK, m.get('作成日', ''), '基本情報')
    f.add('元データファイル名', OK if m.get('元データファイル名') == src_no['file'] else NG,
          m.get('元データファイル名', '') + ('' if m.get('元データファイル名') == src_no['file'] else f'（正本：{src_no["file"]}）'), '基本情報')
    n = len(src_no['rows'])
    a = sum(1 for x in probs_fmt.values() if x == 'A')
    b = sum(1 for x in probs_fmt.values() if x == 'B')
    for k, v in [('対象語句数', n), ('作成問題数', len(info['problems'])), ('A形式', a), ('B形式', b)]:
        f.add(f'記載された{k}', OK if m.get(k) == str(v) else NG, f'記載 {m.get(k, "")}／実際 {v}', '基本情報')
    st = m.get('状態', '')
    f.add('状態', OK if st == 'レビュー前' else (NG if st in ('承認済み', '確定') else CHECK), st, '基本情報')


def check_problem(f, p, src_row, word_cat, kanji):
    t = f'問題{p["num"]:02d}'
    m = p['meta']
    word = src_row['word'] if src_row else None
    # 管理項目
    for k in ['教材No.', '元データ行番号', '語句', '読み', '分類', '出題形式']:
        if k not in m:
            f.add('問題の管理項目', NG, f'{k} がありません', t)
    if src_row is None:
        f.add('元データとの対応', NG, f'元データ行番号 {m.get("元データ行番号")} に対応する行がありません', t)
        return None
    f.add('元データ行番号と問題番号の対応', OK if m.get('元データ行番号') == str(p['num']) else NG,
          f'元データ行番号 {m.get("元データ行番号")}', t)
    for k, sk in [('語句', 'word'), ('読み', 'reading'), ('分類', 'category')]:
        v = m.get(k, '')
        ok = v == src_row[sk]
        f.add(f'{k}（元TSVと完全一致）', OK if ok else NG, '' if ok else f'作問データ「{v}」／元TSV「{src_row[sk]}」', t)
    if '<' in m.get('語句', ''):
        f.add('管理用の語句欄にタグがない', NG, m.get('語句'), t)
    fmt = m.get('出題形式', '')
    f.add('出題形式の値', OK if fmt in ('A', 'B') else NG, fmt, t)

    learner = {}
    # 問題文
    qs = (p['fields'].get('問題文') or '').strip()
    learner['問題文'] = qs
    if not qs:
        f.add('問題文の存在', NG, '', t)
    else:
        plain = ruby_plain(qs)
        exp = f'「{word}」の' + ('意味として正しいものを選びなさい。' if fmt == 'A' else '使い方として正しいものを選びなさい。')
        if plain == exp:
            f.add('問題文が出題形式に対応', OK, '', t)
        elif f'「{word}」' not in plain:
            f.add('問題文が出題形式に対応', NG, f'問題文に「{word}」がありません：{plain}', t)
        else:
            f.add('問題文が出題形式に対応', CHECK, f'基本問題文と異なります：{plain}', t)
    # 選択肢
    ch = p['choices']
    keys = [k for k, _ in ch]
    f.add('選択肢がア・イ・ウの3つ', OK if keys == ['ア', 'イ', 'ウ'] and not p['choice_other_lines'] else NG,
          ('記号：' + '・'.join(keys)) + ((' ／想定外の行：' + ' '.join(p['choice_other_lines'])) if p['choice_other_lines'] else ''), t)
    texts = [x.strip() for _, x in ch]
    if any(not x for x in texts):
        f.add('選択肢の本文', NG, '空の選択肢があります', t)
    plains = [ruby_plain(x) for x in texts]
    dup = len(set(plains)) < len(plains)
    f.add('選択肢の完全一致による重複', NG if dup else OK, '', t)
    for k, x in ch:
        learner[f'選択肢{k}'] = x
    if fmt == 'B':
        stem = word[:-1] if len(word) > 2 else word
        bad = []
        for (k, _), pl in zip(ch, plains):
            if word in pl:
                continue
            if stem in pl:
                continue
            bad.append(k)
        f.add('B形式の各選択肢に対象語句（活用を含む）', CHECK if bad else OK,
              ('語句・語幹が見つからない選択肢：' + '・'.join(bad)) if bad else '語幹一致を含む（活用の正しさは国語レビュー）', t)
    else:
        f.add('B形式の各選択肢に対象語句（活用を含む）', NA, 'A形式', t)
    # 正解
    ans = (p['fields'].get('正解') or '').strip()
    ok_ans = ans in ('ア', 'イ', 'ウ')
    f.add('正解記号が1つで有効', OK if ok_ans else NG, ans, t)
    vr = p['verifications']
    vkeys = [k for k, _, _ in vr]
    f.add('選択肢の検証がア・イ・ウすべてにある', OK if vkeys == ['ア', 'イ', 'ウ'] and not p['verification_other_lines'] else NG,
          ('記号：' + '・'.join(vkeys)) + ((' ／想定外の行：' + ' '.join(p['verification_other_lines'])) if p['verification_other_lines'] else ''), t)
    if any(not r.strip() for _, _, r in vr):
        f.add('検証理由の本文', NG, '理由が空の行があります', t)
    corr = [k for k, kind, _ in vr if kind == '正解']
    f.add('検証欄の「正解」が1つで正解欄と一致', OK if corr == [ans] else NG, f'正解欄 {ans}／検証欄 {"・".join(corr) or "なし"}', t)
    # 解説
    ex = (p['fields'].get('学習者向け解説') or '').strip()
    learner['学習者向け解説'] = ex
    if not ex:
        f.add('学習者向け解説の存在', NG, '', t)
    else:
        lines = ex.split('\n')
        one_para = '\n\n' not in ex and not any(re.match(r'^\s*([-*+#|>]|\d+[.)])', l) for l in lines)
        f.add('学習者向け解説が1段落', OK if one_para else NG, '' if one_para else '空行・箇条書き・見出し・表などがあります', t)
        pl = ruby_plain(ex)
        n = sum(pl.count(c) for c in SENT_END) + (0 if pl and pl[-1] in SENT_END else 1)
        f.add('学習者向け解説の文数（原則1〜3文）', OK if 1 <= n <= 3 else CHECK, f'{n}文（句点などで数えた目安）', t)
        hit = re.findall(r'(?<![ァ-ヺー])[アイウ](?![ァ-ヺー])', pl)
        f.add('学習者向け解説が選択肢記号に依存しない', CHECK if hit else OK, '選択肢記号の可能性：' + '・'.join(hit) if hit else '', t)
    # ふりがな
    for fld, text in learner.items():
        if not text:
            continue
        segs, errs, warns = parse_ruby(text)
        for e in errs:
            f.add('rubyタグの構造', NG, f'{fld}：{e}', t)
        for w in warns:
            f.add('rubyの読みの文字種', CHECK, f'{fld}：{w}', t)
    learner_ok = all(not parse_ruby(x)[1] for x in learner.values() if x)
    if learner_ok:
        f.add('rubyタグの構造', OK, '問題文・選択肢・学習者向け解説', t)
    # 四字熟語の全体へのふりがな
    if src_row['category'] == '四字熟語':
        bad = []
        for fld, text in learner.items():
            plain, spans = ruby_spans(text)
            start = 0
            while True:
                i = plain.find(word, start)
                if i < 0:
                    break
                if not any(s == i and e == i + len(word) for s, e, _ in spans):
                    bad.append(fld)
                start = i + 1
        f.add('出題対象の四字熟語全体へのふりがな', NG if bad else OK, ('不足：' + '、'.join(bad)) if bad else '', t)
    else:
        f.add('出題対象の四字熟語全体へのふりがな', NA, '四字熟語ではない', t)
    # 配当表による確認
    if kanji is None:
        f.add('小4以上・配当表外の漢字へのふりがな', UNV, '学年別漢字配当表が読み込まれていません', t)
    else:
        bad = []
        for fld, text in learner.items():
            for s in parse_ruby(text)[0]:
                if s[0] != 'text':
                    continue
                for c in s[1]:
                    if is_kanji(c):
                        g = kanji.get(c)
                        if g is None or g >= 4:
                            bad.append(f'{fld}「{c}」（{"配当表外" if g is None else f"小{g}"}）')
        f.add('小4以上・配当表外の漢字へのふりがな', NG if bad else OK, '、'.join(bad), t)
    return fmt


def check_composition(f, info, src_no, probs_fmt):
    cats = {}
    for r in src_no['rows']:
        cats.setdefault(r['category'], []).append(r['row'])
    has_reason = bool(info.get('issues_qa'))
    if sorted(cats) != sorted(CATEGORIES) or any(len(v) != 2 for v in cats.values()) or len(src_no['rows']) != 6:
        f.add('出題構成（基本構成の適用）', CHECK, '元TSVの分類の件数が各2語ではないため、基本構成をそのまま適用できません（GP・保護者の判断）', '構成')
        return
    bad = []
    for c in CATEGORIES:
        a = sum(1 for r in cats[c] if probs_fmt.get(r) == 'A')
        b = sum(1 for r in cats[c] if probs_fmt.get(r) == 'B')
        if (a, b) != (STD_COMPOSITION[c]['A'], STD_COMPOSITION[c]['B']):
            bad.append(f'{c} A{a}・B{b}')
    total_a = sum(1 for v in probs_fmt.values() if v == 'A')
    total_b = sum(1 for v in probs_fmt.values() if v == 'B')
    detail = f'A{total_a}・B{total_b}' + ('／基本構成と異なる：' + '、'.join(bad) if bad else '')
    if not bad and (total_a, total_b) == (4, 2):
        f.add('出題構成（A4・B2、分類ごと）', OK, detail + '（分類は元TSVの分類タグで判定）', '構成')
    elif has_reason:
        f.add('出題構成（A4・B2、分類ごと）', CHECK, detail + '／作問上の確認事項に記載があるが、例外理由かどうかは人が判断する'
              '（記載があること自体は例外の理由や承認を意味しない。例外の妥当性はGP・保護者が判断）', '構成')
    else:
        f.add('出題構成（A4・B2、分類ごと）', NG, detail + '／理由の記載なし', '構成')


def check_tables(f, info, src_no, probs_fmt):
    st = info['source_table']
    rows = {r['row']: r for r in src_no['rows']}
    bad = []
    for r in st:
        try:
            n = int(r.get('元データ行番号', ''))
        except ValueError:
            bad.append(f'行番号「{r.get("元データ行番号")}」'); continue
        s = rows.get(n)
        if not s or (r.get('語句'), r.get('読み'), r.get('分類')) != (s['word'], s['reading'], s['category']):
            bad.append(f'{n}行目')
    if len(st) != len(rows):
        bad.append(f'行数 {len(st)}（元TSV {len(rows)}）')
    f.add('「元データ確認」の表と元TSV', NG if bad else OK, '、'.join(bad), '元データ確認')
    ft = info['format_table']
    bad = []
    for r in ft:
        try:
            n = int(r.get('元データ行番号', ''))
        except ValueError:
            bad.append(f'行番号「{r.get("元データ行番号")}」'); continue
        if r.get('出題形式') != probs_fmt.get(n):
            bad.append(f'{n}行目の形式（表 {r.get("出題形式")}／問題 {probs_fmt.get(n)}）')
        if not (r.get('形式選定理由') or '').strip():
            bad.append(f'{n}行目の形式選定理由が空')
    if len(ft) != len(rows):
        bad.append(f'行数 {len(ft)}')
    f.add('「出題形式の振り分け」の表と各問題', NG if bad else OK, '、'.join(bad), '出題形式の振り分け')


def check_duplicates(f, info, dups, cfg, author_files, parsed_cache, expected_author):
    no = info['no']
    here = {w: v for w, v in dups.items() if any(x[0] == no for x in v)}
    blocks = {b.get('語句'): b for b in info['duplicate_blocks']}
    if not here:
        raw = (info['duplicate_raw'] or '').strip()
        f.add('重複語句の管理', OK if raw == '該当なし' else CHECK, '該当なし' if raw == '該当なし' else f'重複語句がないのに記載があります：{raw[:60]}', '重複語句の管理')
        return
    pol = cfg['duplicate_policy']
    probs = {int(p['meta'].get('元データ行番号', 0) or 0): p for p in info['problems']}
    for w, occ in here.items():
        b = blocks.get(w)
        t = f'重複語句「{w}」'
        if b is None:
            f.add('重複語句の管理', NG, '記載がありません', t)
            continue
        others = [x for x in occ if x[0] != no]
        row = [x for x in occ if x[0] == no][0][1]
        cur = probs.get(row, {}).get('meta', {}).get('出題形式') if probs.get(row) else None
        errs = []
        if b.get('今回の教材No.') != f'{no:03d}':
            errs.append(f'今回の教材No.「{b.get("今回の教材No.")}」')
        if b.get('今回の出題形式') != cur:
            errs.append(f'今回の出題形式「{b.get("今回の出題形式")}」（問題では {cur}）')
        other_nos = {f'{x[0]:03d}' for x in others}
        if b.get('もう一方の掲載No.') not in other_nos:
            errs.append(f'もう一方の掲載No.「{b.get("もう一方の掲載No.")}」（元TSV：{"・".join(sorted(other_nos))}）')
        if b.get('もう一方の作問状況') not in ('作問済み', '未作問'):
            errs.append(f'もう一方の作問状況「{b.get("もう一方の作問状況")}」')
        if not (b.get('出題内容の違い') or '').strip():
            errs.append('出題内容の違いが空')
        p = pol.get(w)
        o = b.get('もう一方の出題形式')
        if p is None:
            f.add('重複語句の出題方針', CHECK, '承認された出題方針がありません（GP・保護者の判断）', t)
        elif p == 'AB':
            if {cur, o} != {'A', 'B'}:
                errs.append(f'方針はA・B各1問（今回 {cur}・もう一方 {o}）')
        elif p == 'AA':
            if (cur, o) != ('A', 'A'):
                errs.append(f'方針は両方A（今回 {cur}・もう一方 {o}）')
        # 同じ作問担当者のもう一方の回が作問済みなら、記載と一致するか
        for x in others:
            op = author_files.get(x[0])
            if op:
                oi = parsed_cache(op, expected_author)
                orow = [pp for pp in oi.get('problems', []) if pp['meta'].get('元データ行番号') == str(x[1])]
                ofmt = orow[0]['meta'].get('出題形式') if orow else None
                if ofmt and ofmt != o:
                    errs.append(f'No.{x[0]:03d}の実際の形式 {ofmt} と記載 {o} が異なる')
                if b.get('もう一方の作問状況') == '未作問':
                    f.add('重複語句の作問状況（記録時点と現在）', CHECK,
                          f'No.{x[0]:03d}は記録上は未作問、現在は作問データあり', t)
        f.add('重複語句の管理（自身の作問データ内の割り当て）', NG if errs else OK,
              '、'.join(errs) if errs else f'今回 {cur}・もう一方（No.{b.get("もう一方の掲載No.")}）{o}（{b.get("もう一方の作問状況")}）。他担当者との一致は求めない', t)


def check_selfcheck(f, info, src_no, probs_fmt, answers):
    sc = info['selfcheck_counts']
    if not sc:
        f.add('自己検証の件数・構成', CHECK, '読み取れません', '自己検証')
        return
    cats = {r['row']: r['category'] for r in src_no['rows']}
    actual = {'対象語句数': len(src_no['rows']), '作成問題数': len(info['problems']),
              'A形式': sum(1 for v in probs_fmt.values() if v == 'A'), 'B形式': sum(1 for v in probs_fmt.values() if v == 'B')}
    for c in CATEGORIES:
        for x in 'AB':
            actual[f'{c}{x}形式'] = sum(1 for r, v in probs_fmt.items() if v == x and cats.get(r) == c)
    for k in 'アイウ':
        actual[f'正解{k}'] = sum(1 for a in answers if a == k)
    diff = [f'{k}（記載 {sc.get(k)}／実際 {v}）' for k, v in actual.items() if sc.get(k) != str(v)]
    f.add('自己検証の件数・構成と実際の一致', CHECK if diff else OK, '、'.join(diff), '自己検証')
    allowed = {OK, NG, CHECK, '未検証', NA}
    q = info['selfcheck_quality']
    odd = [r.get('確認項目', '') for r in q if r.get('結果') not in allowed]
    flagged = [f'{r.get("確認項目")}：{r.get("結果")}' for r in q if r.get('結果') in (NG, CHECK, '未検証')]
    if odd:
        f.add('自己検証の結果の表記', CHECK, '想定外の表記：' + '、'.join(odd), '自己検証')
    if flagged:
        f.add('作問者の自己検証で要確認などとされた項目', CHECK, '、'.join(flagged) + '（内容は作問時の確認事項を参照）', '自己検証')


def check_issue_sections(f, info):
    for key, name in [('issues_source', '元データの不備'), ('issues_qa', '作問上の確認事項'), ('proposals', '作問ルールの改善提案')]:
        v = info.get(key)
        if v is None:
            f.add(f'「{name}」欄', NG, '見出しがありません', '確認事項・改善提案')
        elif v:
            n_form = sum(1 for b in v if b['title'])
            n_free = len(v) - n_form
            kinds = '・'.join(x for x in [f'項目形式{n_form}件' if n_form else '', f'自由文{n_free}件' if n_free else ''] if x)
            f.add(f'「{name}」欄', CHECK,
                  f'記載あり（{kinds}）。内容の分類（未解決の懸念／構成の例外理由／参考情報／問題なし）は機械的には行わず、人が判断する。'
                  '記載があること自体は、問題や例外が存在することを意味しない', '確認事項・改善提案')
        else:
            f.add(f'「{name}」欄', OK, 'なし', '確認事項・改善提案')


# ------------------------------------------------------------------ 実行

def validate_file(info, cfg, src, dups, kanji, author_files, parsed_cache, expected_author):
    f = Findings(expected_author, info['no'])
    if not check_file(f, info, cfg, expected_author):
        f.add('解析の継続', NG, '必須見出しが不足しているため、以降の検証を一部行えません')
    no = info['no']
    src_no = src.get(no)
    if src_no is None:
        f.add('元TSVの正本', NG, f'No.{no:03d}の正本TSVがありません')
        return f, {}, []
    rows = {r['row']: r for r in src_no['rows']}
    probs_fmt, answers = {}, []
    seen = []
    for p in info.get('problems', []):
        try:
            rn = int(p['meta'].get('元データ行番号', ''))
        except ValueError:
            rn = None
        seen.append(rn)
        fmt = check_problem(f, p, rows.get(rn), None, kanji)
        if rn is not None and fmt:
            probs_fmt[rn] = fmt
        answers.append((p['fields'].get('正解') or '').strip())
    miss = [r for r in rows if r not in seen]
    dupl = sorted({r for r in seen if r is not None and seen.count(r) > 1})
    f.add('問題数', OK if len(info.get('problems', [])) == 6 else NG, f'{len(info.get("problems", []))}問', '構成')
    f.add('収録漏れ（元TSVの全行）', NG if miss else OK, ('漏れ：' + '、'.join(f'{r}行目' for r in miss)) if miss else '', '構成')
    f.add('重複収録', NG if dupl else OK, ('重複：' + '、'.join(f'{r}行目' for r in dupl)) if dupl else '', '構成')
    check_meta(f, info, cfg, expected_author, src_no, probs_fmt)
    check_tables(f, info, src_no, probs_fmt)
    check_composition(f, info, src_no, probs_fmt)
    check_duplicates(f, info, dups, cfg, author_files, parsed_cache, expected_author)
    check_selfcheck(f, info, src_no, probs_fmt, answers)
    check_issue_sections(f, info)
    dist = {k: answers.count(k) for k in 'アイウ'}
    f.add('正解位置の分布', UNV_REVIEW, f'ア{dist["ア"]}・イ{dist["イ"]}・ウ{dist["ウ"]}（集計のみ。偏りの評価は国語レビュー・GP。並べ替えはしない）', '構成')
    for item in REVIEW_ONLY:
        f.add(item, UNV_REVIEW, '機械的には判定しない', '全問題')
    return f, probs_fmt, answers


def summarize(items):
    c = {r: 0 for r in RESULT_ORDER}
    for x in items:
        c[x['result']] = c.get(x['result'], 0) + 1
    return c


def render_md(no, key, inputs, results, skipped):
    L = [f'# 機械的検証結果_No{no:03d}', '',
         '> この資料は作問者名を含むため、Geminiの参照範囲外（05_レビュー/01_機械的検証/）でのみ管理する。',
         '> 機械的検証は品質の一部を確認するもので、意味・用法などは「未検証（国語レビュー対象）」として国語レビューに引き継ぐ。', '',
         '## 基本情報', '', f'- 教材No.：{no:03d}', f'- 検証キー：{key}', f'- 検証プログラム：goku_validate.py {VALIDATOR_VERSION}', '',
         '## 入力', '', '| 種類 | ファイル | SHA-256 |', '|---|---|---|']
    for k, (name, h) in inputs.items():
        L.append(f'| {k} | {name} | `{h}` |')
    if skipped:
        L += ['', '本番作問データとして扱わなかったファイル：' + '、'.join(skipped)]
    for author, items in results.items():
        c = summarize(items)
        L += ['', f'## {author}', '', '| 区分 | 件数 |', '|---|---:|'] + [f'| {r} | {c.get(r, 0)} |' for r in RESULT_ORDER]
        for r in [NG, CHECK]:
            sel = [x for x in items if x['result'] == r]
            L += ['', f'### {r}', '']
            L += [f'- {x["target"]}｜{x["item"]}：{x["detail"]}' for x in sel] or ['なし']
        L += ['', '### 全項目', '', '| 対象 | 項目 | 結果 | 詳細 |', '|---|---|---|---|']
        for x in items:
            d = x['detail'].replace('|', '｜').replace('\n', ' ')
            L.append(f'| {x["target"]} | {x["item"]} | {x["result"]} | {d} |')
    return '\n'.join(L) + '\n'


def run(cfg, nos, out_dir, *, single=False):
    src = load_source(cfg['anki_goku_dir'])
    dups = find_duplicates(src)
    kanji = load_kanji_table(cfg['kanji_table']) if os.path.exists(cfg['kanji_table']) else None
    kanji_sha = sha256_file(cfg['kanji_table']) if kanji is not None else 'なし'
    prog = program_hash()
    cfg_sig = sha256_bytes(json.dumps({k: cfg[k] for k in ['approved_versions', 'duplicate_policy']}, ensure_ascii=False, sort_keys=True).encode())
    all_src_sig = sha256_bytes(''.join(f'{n}:{src[n]["sha256"]}' for n in sorted(src)).encode())
    cache = {}

    def parsed(path, author):
        if path not in cache:
            cache[path] = parse_problem_file(path, author)
        return cache[path]

    os.makedirs(out_dir, exist_ok=True)
    hist = os.path.join(out_dir, '検証履歴.csv')
    outputs = []
    afiles = {}
    skipped_all = []
    for a in cfg['authors']:
        files, skipped = find_problem_files(a['dir'])
        afiles[a['name']] = files
        skipped_all += [f'{a["name"]}/{s}' for s in skipped]
    for no in nos:
        if no not in src:
            print(f'No.{no:03d}：正本TSVがありません（スキップ）')
            continue
        inputs = {'元TSV': (src[no]['file'], src[no]['sha256']), '学年別漢字配当表': (os.path.basename(cfg['kanji_table']), kanji_sha),
                  '全正本TSV（重複語句の判定用）': ('語句フォルダ直下の正本', all_src_sig), '検証条件（承認版・重複語句の方針）': ('設定', cfg_sig),
                  '検証プログラム': (f'goku_common.py + goku_validate.py {VALIDATOR_VERSION}', prog)}
        results, data = {}, {}
        authors = [a for a in cfg['authors'] if no in afiles[a['name']]] if single else cfg['authors']
        if single and len(authors) != 1:
            print(f'No.{no:03d}：単独案には作問データが1件必要です（{len(authors)}件）')
            continue
        for a in authors:
            p = afiles[a['name']].get(no)
            if not p:
                results[a['name']] = [dict(author=a['name'], no=no, target='ファイル全体', item='作問データの存在', result=NG, detail='ファイルがありません')]
                continue
            info = parsed(p, a['name'])
            inputs[f'作問データ（{a["name"]}）'] = (info['file'], info['sha256'])
            for occurrences in dups.values():
                if any(occ[0] == no for occ in occurrences):
                    for paired_no, *_ in occurrences:
                        paired_path = afiles[a['name']].get(paired_no)
                        if paired_no != no and paired_path:
                            paired = parsed(paired_path, a['name'])
                            inputs[f'関連作問データ No.{paired_no:03d}（{a["name"]}）'] = (paired['file'], paired['sha256'])
            fnd, probs_fmt, answers = validate_file(info, cfg, src, dups, kanji, afiles[a['name']], parsed, a['name'])
            results[a['name']] = fnd.items
            data[a['name']] = dict(formats={str(k): v for k, v in probs_fmt.items()}, answers=answers)
        key = sha256_bytes(json.dumps({k: v[1] for k, v in inputs.items()}, ensure_ascii=False, sort_keys=True).encode())[:12]
        base = os.path.join(out_dir, f'検証結果_No{no:03d}_{key}')
        payload = dict(no=no, key=key, validator=VALIDATOR_VERSION, inputs={k: dict(file=v[0], sha256=v[1]) for k, v in inputs.items()},
                       results=results, summary={a: summarize(v) for a, v in results.items()}, formats=data)
        existed = os.path.exists(base + '.json')
        with open(base + '.json', 'w', encoding='utf-8') as fp:
            json.dump(payload, fp, ensure_ascii=False, indent=1)
        with open(base + '.md', 'w', encoding='utf-8') as fp:
            fp.write(render_md(no, key, inputs, results, skipped_all))
        new_hist = not os.path.exists(hist)
        with open(hist, 'a', encoding='utf-8-sig' if new_hist else 'utf-8', newline='') as fp:
            w = csv.writer(fp)
            if new_hist:
                w.writerow(['実行日時', '教材No.', '検証キー', '結果ファイル', '再生成か', '検証プログラム'] +
                           [f'{a["name"]}_{r}' for a in cfg['authors'] for r in [NG, CHECK, UNV_REVIEW, UNV]])
            row = [jst_now(), f'{no:03d}', key, os.path.basename(base) + '.json/.md', '同一条件の再生成' if existed else '新規', VALIDATOR_VERSION]
            for a in cfg['authors']:
                s = summarize(results.get(a['name'], []))
                row += [s.get(r, '') for r in [NG, CHECK, UNV_REVIEW, UNV]]
            w.writerow(row)
        outputs.append((no, base, payload['summary'], existed))
        print(f'No.{no:03d} 検証キー {key}' + ('（同一条件の再生成）' if existed else '') + ' ' +
              ' ／ '.join(f'{a}: NG {s[NG]}・要確認 {s[CHECK]}・未検証(国語) {s[UNV_REVIEW]}・未検証 {s[UNV]}' for a, s in payload['summary'].items()))
    if skipped_all:
        print('本番作問データとして扱わなかったファイル：' + '、'.join(skipped_all))
    return outputs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', required=True)
    ap.add_argument('--nos', required=True)
    ap.add_argument('--out', help='出力先（省略時は設定の output_dir）')
    a = ap.parse_args()
    cfg = load_config(a.config)
    run(cfg, parse_nos(a.nos), a.out or cfg['output_dir'])


if __name__ == '__main__':
    main()
