"""元データ（正本TSV）を、修正前にバックアップする。

usage: python3 -I backup.py <Anki用データフォルダ> <survey出力フォルダ> <バックアップ先フォルダ（新規）>

- 正本の一覧は、survey.py が出力した 00_調査対象ファイル一覧.csv の「正本（集計対象）」の行を使う。
- 一覧の作成後にファイルが変わっていたら（SHA-256が違えば）中断する。先に survey.py を実行し直すこと。
- 更新日時を保ってコピーし、コピー後のSHA-256が元と一致することを確かめる。
- バックアップ先に「バックアップ一覧.csv」（区分・No.・パス・バイト数・SHA-256）を書き出す。
- バックアップ先がすでに存在する場合は、上書きせずに中断する。
"""
import sys, os, csv, shutil, hashlib, unicodedata

SRC, SURVEY, DST = sys.argv[1:4]
if os.path.exists(DST):
    sys.exit(f'中断：バックアップ先がすでに存在します：{DST}')
inv = os.path.join(SURVEY, '00_調査対象ファイル一覧.csv')
rows = [r for r in list(csv.reader(open(inv, encoding='utf-8-sig')))[1:] if r[2].startswith('正本')]

# ファイル名の文字表現（NFC/NFD）の違いを吸収して、実際のパスを引けるようにする
raw = {}
for cat in ('漢字', '語句'):
    for f in os.listdir(os.path.join(SRC, cat)):
        raw[unicodedata.normalize('NFC', cat + '/' + f)] = os.path.join(SRC, cat, f)

sha = lambda p: hashlib.sha256(open(p, 'rb').read()).hexdigest()
for r in rows:  # コピーを始める前に、全ファイルが一覧の作成時から変わっていないことを確認
    if sha(raw[r[3]]) != r[-1]:
        sys.exit(f'中断：一覧の作成後に変更されています：{r[3]}（survey.py を実行し直してください）')

os.makedirs(os.path.join(DST, '漢字')); os.makedirs(os.path.join(DST, '語句'))
manifest = []
for r in rows:
    src, dst = raw[r[3]], os.path.join(DST, r[3])
    shutil.copy2(src, dst)
    if sha(dst) != r[-1]:
        sys.exit(f'中断：コピー後のSHA-256が一致しません：{r[3]}')
    manifest.append([r[0], r[1], r[3], r[10], r[-1]])
with open(os.path.join(DST, 'バックアップ一覧.csv'), 'w', encoding='utf-8-sig', newline='') as fp:
    w = csv.writer(fp)
    w.writerow(['区分', 'No.', '元のパス（Anki用データ/からの相対）', 'バイト数', 'SHA-256'])
    w.writerows(manifest)
print(f'バックアップ完了：{len(manifest)}ファイル')
