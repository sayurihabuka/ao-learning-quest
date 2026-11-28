"""語句問題の状態管理表・重複語句管理表を初期化する（第1段階：作成と初期値の設定のみ）。

usage: python3 -I goku_status.py --config <設定JSON> init [--out <出力先>]

- 状態管理表.csv：教材No.・元データ行番号ごとに1行。5種類の状態（作問状態・レビュー状態・採用区分・承認状態・
  確定データ保存状態）を別々の列で管理する（語句問題比較・採用ルール 24-5）。作問状態は作問担当者ごとに持つ。
- 重複語句管理表.csv：全正本TSVから重複語句を洗い出し、作問担当者ごとの作問段階の割り当て・最終採用の割り当て・
  未作問の回への引き継ぎ事項を分けて記録する（他担当者との一致は求めない）。
- どちらも作問者名を含むため、Geminiの参照範囲外（05_レビュー/01_機械的検証/）に置く。
- すでにある表は上書きしない（状態の更新方法・状態遷移は後続の技術設計で決める）。
"""
import argparse, csv, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from goku_common import *  # noqa


def write_new(path, header, rows):
    if os.path.exists(path):
        print(f'{os.path.basename(path)} はすでにあるため、上書きしません')
        return False
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    print(f'{os.path.basename(path)} を作成しました（{len(rows)}行）')
    return True


def init(cfg, out):
    os.makedirs(out, exist_ok=True)
    src = load_source(cfg['anki_goku_dir'])
    names = [a['name'] for a in cfg['authors']]
    files = {a['name']: find_problem_files(a['dir'])[0] for a in cfg['authors']}
    header = ['教材No.', '元データ行番号', '語句', '分類'] + [f'作問状態_{n}' for n in names] + \
             ['レビュー状態', '採用区分', '承認状態', '確定データ保存状態', '最終出題形式', '採用元', '比較資料', '備考']
    rows = []
    for no in sorted(src):
        for r in src[no]['rows']:
            rows.append([f'{no:03d}', r['row'], r['word'], r['category']] +
                        ['作問済み' if no in files[n] else '未作問' for n in names] +
                        ['未レビュー', '未決定', '未承認', '未保存', '', '', '', ''])
    write_new(os.path.join(out, '状態管理表.csv'), header, rows)

    dups = find_duplicates(src)
    plan = {}  # (作問担当, 語句, No.) -> (形式, 状況)
    for n in names:
        for no, p in files[n].items():
            info = parse_problem_file(p, n)
            for pr in info.get('problems', []):
                w, f = pr['meta'].get('語句'), pr['meta'].get('出題形式')
                if w in dups:
                    plan[(n, w, no)] = (f, '作問済み')
            for b in info.get('duplicate_blocks', []):
                w = b.get('語句')
                try:
                    other = int(b.get('もう一方の掲載No.', ''))
                except ValueError:
                    continue
                if (n, w, other) not in plan:
                    plan[(n, w, other)] = (b.get('もう一方の出題形式', ''), f'予定（No.{no:03d}の作問時に記録）')
    header = ['語句', '掲載No.', '元データ行番号', '分類', '基本方針'] + \
             [x for n in names for x in (f'{n}_作問段階の割り当て', f'{n}_状況')] + \
             ['最終採用形式', '承認状態', '未作問の回への引き継ぎ事項', '構成確認結果']
    rows = []
    for w in sorted(dups, key=lambda w: min(x[0] for x in dups[w])):
        for no, row, cat in dups[w]:
            pol = cfg['duplicate_policy'].get(w, '')
            pol_t = {'AB': 'A形式・B形式を各1問', 'AA': '異なるA形式を2問'}.get(pol, '方針未定（GP・保護者の判断）')
            line = [w, f'{no:03d}', row, cat, pol_t]
            for n in names:
                f, st = plan.get((n, w, no), ('', '未作問'))
                line += [f, st]
            line += ['', '未承認', '最終採用後に記録', '未確認']
            rows.append(line)
    write_new(os.path.join(out, '重複語句管理表.csv'), header, rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', required=True)
    ap.add_argument('command', choices=['init'])
    ap.add_argument('--out', help='出力先（省略時は設定の output_dir）')
    a = ap.parse_args()
    cfg = load_config(a.config)
    init(cfg, a.out or cfg['output_dir'])


if __name__ == '__main__':
    main()
