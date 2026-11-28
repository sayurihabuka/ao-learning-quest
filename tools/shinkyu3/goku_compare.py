"""語句問題の匿名比較資料を作る（元データ・作問データには書き込まない）。

usage: python3 -I goku_compare.py --config <設定JSON> --nos 1 [--out-compare <比較資料の出力先>] [--out-manage <対応表の出力先>]

- 先に goku_validate.py を実行しておく。同じ入力・条件の検証結果がない場合や、NG がある場合は作らない。
- X・Y は教材No.ごとに無作為に割り当て、匿名化対応表（Geminiの参照範囲外）に記録して固定する。
- 比較資料は上書きしない。入力が変わった場合だけ、新しい版（語句比較_NoNNN_第N版.md）として作る。
- 作問者を特定できる語（設定の leak_patterns）が比較資料に残っている場合は、保存せずに報告する。本文は書き換えない。
"""
import argparse, csv, json, os, re, secrets, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from goku_common import *  # noqa
import goku_validate as V

COMPARE_VERSION = '1.0'
MAP_COLUMNS = ['教材No.', 'X', 'Y', '割当方法', '割当日時', '比較資料ファイル名', '比較資料版', '検証キー',
               'X元ファイルSHA256', 'Y元ファイルSHA256', '元TSV_SHA256', '比較プログラムSHA256', '作成日時']


def compare_program_hash():
    return sha256_file(os.path.abspath(__file__))


def read_map(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def append_map(path, row):
    new = not os.path.exists(path)
    with open(path, 'a', encoding='utf-8-sig' if new else 'utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=MAP_COLUMNS)
        if new:
            w.writeheader()
        w.writerow(row)


def policy_text(p):
    return {'AB': 'A形式・B形式を各1問', 'AA': '異なるA形式の問題を2問'}.get(p, '承認された方針なし（GP・保護者の判断）')


def load_dup_final(manage_dir):
    """重複語句管理表から、最終採用形式と承認状態を読む（作問段階の割り当ては使わない）"""
    p = os.path.join(manage_dir, '重複語句管理表.csv')
    out = {}
    if os.path.exists(p):
        with open(p, encoding='utf-8-sig', newline='') as f:
            for r in csv.DictReader(f):
                out[(r['語句'], int(r['掲載No.']))] = (r.get('最終採用形式') or '', r.get('承認状態') or '未承認')
    return out


def blocks_for_problem(blocks, num):
    hit, rest = [], []
    for b in blocks or []:
        tgt = b['kv'].get('対象問題', '')
        if tgt == f'問題{num:02d}':
            hit.append(b)
        else:
            rest.append(b)
    return hit, rest


def render(no, ver, today, src_no, dups, cfg, X, Y, val, dup_final):
    """X, Y：parse_problem_file の結果。val：検証結果（payload）。作問者名は出力しない"""
    rows = src_no['rows']
    fx = {int(p['meta'].get('元データ行番号', 0) or 0): p for p in X['problems']}
    fy = {int(p['meta'].get('元データ行番号', 0) or 0): p for p in Y['problems']}
    reason = {}
    for lab, info in (('X', X), ('Y', Y)):
        for r in info['format_table']:
            reason[(lab, r.get('元データ行番号'))] = r.get('形式選定理由', '')
    av = cfg['approved_versions']
    L = [f'# 語句比較_No{no:03d}', '', '## 基本情報', '',
         f'- 教材No.：{no:03d}', f'- 対象語句数：{len(rows)}', f'- 比較対象問題数：{len(X["problems"]) + len(Y["problems"])}',
         f'- 比較資料版：第{ver}版', f'- 作成日：{today}', f'- 作問ルール：{av["作問ルール"]}', f'- 作問指示テンプレート：{av["作問指示テンプレート"]}',
         f'- 比較・採用ルール：{av["比較・採用ルール"]}', '- 状態：レビュー前', '',
         '## 対象語句一覧', '', '| 元データ行番号 | 語句 | 読み | 分類 |', '|---:|---|---|---|']
    L += [f'| {r["row"]} | {r["word"]} | {r["reading"]} | {r["category"]} |' for r in rows]
    L += ['', '## 出題形式一覧', '', '| 元データ行番号 | 語句 | 分類 | X | Y |', '|---:|---|---|---|---|']
    for r in rows:
        L.append(f'| {r["row"]} | {r["word"]} | {r["category"]} | {fx[r["row"]]["meta"].get("出題形式")} | {fy[r["row"]]["meta"].get("出題形式")} |')
    L += ['', '## 語句同士の関係性', '', '### 問題案Xの見解', '', (X['relations'] or '').strip() or 'なし', '',
          '### 問題案Yの見解', '', (Y['relations'] or '').strip() or 'なし', '', '## 重複語句の制約', '']
    here = {w: v for w, v in dups.items() if any(x[0] == no for x in v)}
    if not here:
        L.append('該当なし')
    for w, occ in here.items():
        row = [x for x in occ if x[0] == no][0][1]
        for x in [x for x in occ if x[0] != no]:
            fin, st = dup_final.get((w, x[0]), ('', '未承認'))
            p = cfg['duplicate_policy'].get(w)
            if p == 'AA':
                need = 'A'
            elif fin and p == 'AB':
                need = 'B' if fin == 'A' else 'A'
            else:
                need = '未定（もう一方の掲載回が未採用のため、両方の採用時に構成を確認する）'
            L += [f'- 語句：{w}', f'- 今回の教材No.：{no:03d}', f'- もう一方の掲載No.：{x[0]:03d}',
                  f'- 基本方針：{policy_text(p)}（決定事項D-25）', f'- もう一方の採用形式：{fin or "未採用"}', f'- もう一方の承認状態：{st}',
                  f'- 今回必要な出題形式：{need}',
                  f'- 問題案Xの今回の形式：{fx[row]["meta"].get("出題形式")}', f'- 問題案Yの今回の形式：{fy[row]["meta"].get("出題形式")}',
                  '- 備考：作問段階でのもう一方の掲載回の予定形式は、匿名性を保つため記載しない。', '']
    rest_x_qa, rest_y_qa = [], []
    src_issue = {'X': X.get('issues_source') or [], 'Y': Y.get('issues_source') or []}
    used_src = set()
    for r in rows:
        n = r['row']
        L += ['', f'## 比較{n:02d}', '', f'- 教材No.：{no:03d}', f'- 元データ行番号：{n}', f'- 語句：{r["word"]}', f'- 読み：{r["reading"]}',
              f'- 分類：{r["category"]}', '', '### 元データ', '', f'- 意味：{r["meaning"]}', f'- 例文：{r["example"]}', f'- 仲間：{r["nakama"]}']
        notes = []
        for lab in 'XY':
            for i, b in enumerate(src_issue[lab]):
                if b['kv'].get('元データ行番号') == str(n):
                    notes.append((lab, b))
                    used_src.add((lab, i))
        if not notes:
            L.append('- 確認事項：なし（元データについての作問者からの指摘なし）')
        else:
            L += ['- 確認事項：作問者からの指摘あり（下記。確定した不備ではなく、未確定の確認事項）', '',
                  '#### 元データに関する作問者からの指摘（未確定の確認事項・原文のまま）', '']
            for lab, b in notes:
                L += [f'問題案{lab}の作問者からの指摘：', '', b['raw'].replace('#### ', '##### '), '']
            L.append('※ 上の「元データの内容」は作問者が転記したもの。元TSVの原文は、この比較欄の「意味・例文・仲間」を参照。')
        for lab, info, fmap, rest in (('X', X, fx, rest_x_qa), ('Y', Y, fy, rest_y_qa)):
            p = fmap[n]
            L += ['', f'### 問題案{lab}', '', f'- 出題形式：{p["meta"].get("出題形式")}', f'- 形式選定理由：{reason.get((lab, str(n)), "")}']
            for fld in ['問題文', '選択肢', '正解', '学習者向け解説', '選択肢の検証']:
                L += ['', f'#### {fld}', '', (p['fields'].get(fld) or '').strip()]
            hit, _ = blocks_for_problem(info.get('issues_qa'), p['num'])
            L += ['', '#### 作問時の確認事項', '']
            if hit:
                L.append('（作問者による記載・原文のまま。確定した評価ではない）')
                for b in hit:
                    L += ['', b['raw'].replace('#### ', '##### ')]
            else:
                L.append('なし')
            if n == rows[-1]['row']:
                nums = {f'問題{q["num"]:02d}' for q in info['problems']}
                rest.extend(b for b in (info.get('issues_qa') or []) if b['kv'].get('対象問題', '') not in nums)
    # 機械的検証結果（作問者名は出さず X・Y で示す）
    lab_of = {X['author']: 'X', Y['author']: 'Y'}
    L += ['', '## 機械的検証結果', '', f'- 検証キー：{val["key"]}', f'- 元データとの対応：{"OK" if all(val["summary"][a][NG] == 0 for a in lab_of) else "NG"}',
          f'- 対象語句数：{len(rows)}', f'- 比較対象問題数：{len(X["problems"]) + len(Y["problems"])}']
    for a, lab in sorted(lab_of.items(), key=lambda x: x[1]):
        fm = val['formats'][a]['formats']
        L += [f'- 問題案{lab}のA形式：{sum(1 for v in fm.values() if v == "A")}', f'- 問題案{lab}のB形式：{sum(1 for v in fm.values() if v == "B")}']
    def res(item_prefix):
        rs = [x['result'] for a in lab_of for x in val['results'][a] if x['item'].startswith(item_prefix)]
        return NG if NG in rs else (CHECK if CHECK in rs else ('OK' if rs else '未検証'))
    L += [f'- 選択肢数：{res("選択肢がア・イ・ウ")}', f'- 正解記号の構造：{res("検証欄の「正解」")}', f'- rubyタグの構造：{res("rubyタグの構造")}',
          f'- 四字熟語全体へのふりがな：{res("出題対象の四字熟語")}', f'- 小4以上・配当表外の漢字へのふりがな：{res("小4以上・配当表外")}',
          '- 匿名化確認：OK（作問者を特定できる語の自動確認で該当なし）',
          f'- 未解決の機械的な不備：{"なし" if all(val["summary"][a][NG] == 0 for a in lab_of) else "あり"}', '',
          '### 要確認とされた項目', '']
    chk = []
    for a, lab in sorted(lab_of.items(), key=lambda x: x[1]):
        for x in val['results'][a]:
            # 作問者の自己検証表は比較資料に載せない（P-5）。その表に関する項目も除く
            if x['result'] == CHECK and x['target'] != '自己検証':
                chk.append(f'- 問題案{lab}｜{x["target"]}｜{x["item"]}：{x["detail"]}')
    L += chk or ['なし']
    L += ['', '### 未検証（国語レビュー対象）', '', '次の項目は機械的には判定していない。国語レビューで確認する。', '']
    L += [f'- {x}' for x in V.REVIEW_ONLY]
    L += ['- 正解位置の偏りの評価（集計：' + '／'.join(
        f'問題案{lab} ' + [x['detail'].split('（')[0] for x in val['results'][a] if x['item'] == '正解位置の分布'][0]
        for a, lab in sorted(lab_of.items(), key=lambda x: x[1])) + '）']
    L += ['', '## 国語レビューへの引き継ぎ事項', '',
          '- 作問者による「作問時の確認事項」と「元データに関する指摘」は、確定した評価・不備ではない。問題を独立に評価したうえで、その妥当性も検討する。']
    for lab, rest in (('X', rest_x_qa), ('Y', rest_y_qa)):
        for b in rest:
            L += ['', f'問題案{lab}の作問者による記載（特定の問題に対応しないもの・原文のまま。未解決の懸念・構成の例外理由・参考情報・問題なしのいずれに当たるかは、機械的には分類せず人が判断する。記載があること自体は、問題や例外が存在することを意味しない）：',
                  '', b['raw'].replace('#### ', '##### ')]
    for lab in 'XY':
        for i, b in enumerate(src_issue[lab]):
            if (lab, i) not in used_src:
                L += ['', f'問題案{lab}の作問者による元データの指摘（行を特定できないもの・原文のまま）：', '', b['raw'].replace('#### ', '##### ')]
    if not any([rest_x_qa, rest_y_qa]) and all((lab, i) in used_src for lab in 'XY' for i in range(len(src_issue[lab]))):
        L += ['- そのほかの引き継ぎ事項：なし']
    return '\n'.join(L).rstrip() + '\n'


def leak_scan(text, patterns):
    hits = []
    for pat in patterns:
        for m in re.finditer(re.escape(pat), text):
            line = text.count('\n', 0, m.start()) + 1
            hits.append((pat, line, text.splitlines()[line - 1][:80]))
    return hits


def run(cfg, nos, compare_dir, manage_dir, val_dir):
    src = load_source(cfg['anki_goku_dir'])
    dups = find_duplicates(src)
    map_path = os.path.join(manage_dir, '匿名化対応表.csv')
    dup_final = load_dup_final(manage_dir)
    today = jst_now()[:10]
    os.makedirs(compare_dir, exist_ok=True)
    os.makedirs(manage_dir, exist_ok=True)
    rc = 0
    for no in nos:
        # 同じ条件で検証し直し、その検証キーの結果を使う
        outs = V.run(cfg, [no], val_dir)
        if not outs:
            rc = 1; continue
        _, base, summary, _ = outs[0]
        val = json.load(open(base + '.json', encoding='utf-8'))
        names = [a['name'] for a in cfg['authors']]
        if any(val['summary'].get(a, {}).get(NG, 1) for a in names):
            print(f'No.{no:03d}：機械的検証でNGがあるため、比較資料を作りません（{os.path.basename(base)}.md を参照）')
            rc = 1; continue
        afiles = {a['name']: find_problem_files(a['dir'])[0][no] for a in cfg['authors']}
        infos = {a: parse_problem_file(p, a) for a, p in afiles.items()}
        rows = [r for r in read_map(map_path) if int(r['教材No.']) == no]
        if rows:
            X, Y = rows[0]['X'], rows[0]['Y']
            method, assigned = rows[0]['割当方法'], rows[0]['割当日時']
        else:
            X, Y = (names[0], names[1]) if secrets.randbelow(2) == 0 else (names[1], names[0])
            method, assigned = '無作為（secrets）', jst_now()
        sig = (infos[X]['sha256'], infos[Y]['sha256'], src[no]['sha256'], val['key'], compare_program_hash())
        last = rows[-1] if rows else None
        if last and (last['X元ファイルSHA256'], last['Y元ファイルSHA256'], last['元TSV_SHA256'], last['検証キー'],
                     last.get('比較プログラムSHA256', '')) == sig \
                and os.path.exists(os.path.join(compare_dir, last['比較資料ファイル名'])):
            print(f'No.{no:03d}：入力・検証条件が前回と同じため、新しい版は作りません（{last["比較資料ファイル名"]} 第{last["比較資料版"]}版）')
            continue
        ver = (int(last['比較資料版']) + 1) if last else 1
        fname = f'語句比較_No{no:03d}.md' if ver == 1 else f'語句比較_No{no:03d}_第{ver}版.md'
        out = os.path.join(compare_dir, fname)
        if os.path.exists(out):
            print(f'No.{no:03d}：{fname} がすでにあるため、上書きしません'); rc = 1; continue
        text = render(no, ver, today, src[no], dups, cfg, infos[X], infos[Y], val, dup_final)
        hits = leak_scan(text, cfg['leak_patterns'])
        if hits:
            print(f'No.{no:03d}：作問者を特定できる可能性のある語が見つかったため、比較資料を保存しません（本文は書き換えていません）')
            for pat, line, ctx in hits:
                print(f'  「{pat}」 {line}行目：{ctx}')
            rc = 2; continue
        with open(out, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
        append_map(map_path, {'教材No.': f'{no:03d}', 'X': X, 'Y': Y, '割当方法': method, '割当日時': assigned,
                              '比較資料ファイル名': fname, '比較資料版': ver, '検証キー': val['key'],
                              'X元ファイルSHA256': infos[X]['sha256'], 'Y元ファイルSHA256': infos[Y]['sha256'],
                              '元TSV_SHA256': src[no]['sha256'], '比較プログラムSHA256': sig[4], '作成日時': jst_now()})
        print(f'No.{no:03d}：{fname}（第{ver}版、{len(text.encode("utf-8")):,}バイト）を作成。X・Yの割り当ては匿名化対応表に記録')
    return rc


def render_single(no, source, info, val):
    problems = {int(p['meta']['元データ行番号']): p for p in info['problems']}
    reasons = {r.get('元データ行番号'): r.get('形式選定理由', '') for r in info['format_table']}
    lines = [f'# 語句単独レビュー_No{no:03d}', '', f'- 教材No.：{no:03d}',
             f'- 対象語句数：{len(source["rows"])}', f'- 検証キー：{val["key"]}',
             '- 機械的検証：NG 0件', '',
             '## レビュー方法', '',
             '各問について、元データとの整合性、出題形式、正解の一意性、誤答選択肢、表記・ふりがな、学習者向け解説を評価してください。',
             '採用推奨区分は「現案採用」「改善採用」「再作問」「保留」のいずれかです。',
             '語句の意味と学習者向け解説は、確定時に別の必須項目として確認してください。']
    for row in source['rows']:
        n = row['row']
        problem = problems[n]
        lines += ['', f'## 問題{n:02d}', '', f'- 語句：{row["word"]}', f'- 読み：{row["reading"]}',
                  f'- 分類：{row["category"]}', f'- 語句の意味（元データ）：{row["meaning"]}',
                  f'- 元データの例文：{row["example"]}', f'- 仲間：{row["nakama"]}',
                  f'- 出題形式：{problem["meta"]["出題形式"]}', f'- 形式選定理由：{reasons.get(str(n), "")}']
        for field in ('問題文', '選択肢', '正解', '学習者向け解説', '選択肢の検証'):
            lines += ['', f'### {field}', '', problem['fields'].get(field) or '']
    lines += ['', '## 確認事項', '', '作問時の記載は、レビューで妥当性を確認してください。']
    for field in ('issues_qa', 'issues_source'):
        lines.extend(block['raw'] for block in info.get(field) or [])
    checks = [f'- {x["target"]}｜{x["item"]}：{x["detail"]}'
              for results in val['results'].values() for x in results
              if x['result'] == CHECK and x['target'] != '自己検証']
    lines += ['', '### 機械的検証の要確認', '', *(checks or ['なし'])]
    return '\n'.join(lines) + '\n'


def run_single(cfg, nos, review_dir, val_dir):
    source = load_source(cfg['anki_goku_dir'])
    outputs = V.run(cfg, nos, val_dir, single=True)
    rc = int(len(outputs) != len(nos))
    os.makedirs(review_dir, exist_ok=True)
    for no, base, summary, _ in outputs:
        author, = summary
        if summary[author][NG]:
            print(f'No.{no:03d}：検証NGのため単独レビュー資料の生成を保留')
            rc = 1
            continue
        author_dir = next(a['dir'] for a in cfg['authors'] if a['name'] == author)
        info = parse_problem_file(find_problem_files(author_dir)[0][no], author)
        with open(base + '.json', encoding='utf-8') as f:
            val = json.load(f)
        document = render_single(no, source[no], info, val)
        patterns = [*cfg['leak_patterns'], *(a['name'] for a in cfg['authors']), 'file://', '/Users/', '/Volumes/']
        if leak_scan(document, patterns):
            print(f'No.{no:03d}：識別情報の確認が必要なため単独レビュー資料の生成を保留')
            rc = 1
            continue
        path = os.path.join(review_dir, f'語句単独レビュー_No{no:03d}.md')
        if os.path.exists(path):
            with open(path, encoding='utf-8') as f:
                if f.read() == document:
                    continue
            print(f'No.{no:03d}：既存の単独レビュー資料があるため生成を保留')
            rc = 1
            continue
        with open(path, 'x', encoding='utf-8') as f:
            f.write(document)
        print(f'No.{no:03d}：単独レビュー資料を生成')
    return rc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', required=True)
    ap.add_argument('--nos', required=True)
    ap.add_argument('--out-compare', help='比較資料の出力先（省略時は設定の compare_dir）')
    ap.add_argument('--out-manage', help='匿名化対応表・検証結果の出力先（省略時は設定の output_dir）')
    ap.add_argument('--single', action='store_true', help='各回1件の作問データから単独レビュー資料を生成')
    a = ap.parse_args()
    cfg = load_config(a.config)
    md = a.out_manage or cfg['output_dir']
    review_dir = a.out_compare or cfg['compare_dir']
    nos = parse_nos(a.nos)
    sys.exit(run_single(cfg, nos, review_dir, md) if a.single else run(cfg, nos, review_dir, md, md))


if __name__ == '__main__':
    main()
