"""元データ（survey.py の出力CSV）を、教材の書き起こし（照合データJSON）と機械的に照合し、重複を分析する。

usage: python3 -I recheck.py <survey出力フォルダ> <照合データフォルダ> <設定JSON>

入力：
  <survey出力フォルダ>/10_漢字_例文一覧.csv, 11_漢字_解答箇所一覧.csv, 20_語句_一覧.csv（survey.py の出力）
  <照合データフォルダ>/NN.json（教材の書き起こし。NN=No.）, verify_fixes.json（語句の意味などの再確認結果）
  <設定JSON>：復習回のNo.・範囲区分・許容する差（README参照）
出力（<survey出力フォルダ>に書き込む）：
  30_教材照合_No別.csv, 31_教材照合_差分一覧.csv, 32_教材書き起こし一覧.csv,
  13_漢字_重複分析.csv, 14_漢字_範囲別件数.csv, 21_語句_重複語句.csv, recheck_summary.json
"""
import sys, json, csv, glob, re, collections, os

OUT, CMP, CONF = sys.argv[1], sys.argv[2], sys.argv[3]
cfg = json.load(open(CONF, encoding='utf-8'))
REVIEW_NOS = set(cfg.get('review_nos_without_tsv', []))          # TSVを作らない復習回


def parse_nos(spec):
    """[29, "30-32", 35] のような指定を、No.の集合にする（"a-b" は a〜b の範囲）"""
    nos = set()
    for x in spec:
        if isinstance(x, int): nos.add(x)
        else:
            a, _, b = str(x).partition('-')
            nos.update(range(int(a), int(b or a) + 1))
    return nos


def label(nos):
    """{1,2,3,5} → "No.1〜3・5" のように、連続するNo.をまとめて表示する"""
    s = sorted(nos); parts = []; i = 0
    while i < len(s):
        j = i
        while j + 1 < len(s) and s[j + 1] == s[j] + 1: j += 1
        parts.append(f'{s[i]}〜{s[j]}' if j > i else f'{s[i]}'); i = j + 1
    return 'No.' + '・'.join(parts) if parts else '該当なし'


# チャレンジ範囲の教材No.（それ以外は通常範囲）。連続していなくてもよい
if 'challenge_nos' in cfg and 'normal_range_max_no' in cfg:
    sys.exit('設定エラー：challenge_nos と normal_range_max_no は同時に指定できません（challenge_nos を使ってください）')
if 'challenge_nos' in cfg:
    CHALLENGE = parse_nos(cfg['challenge_nos'])
elif 'normal_range_max_no' in cfg:  # 旧形式（互換用）：この番号より後をすべてチャレンジ範囲とする
    CHALLENGE = set(range(cfg['normal_range_max_no'] + 1, 1000))
else:
    sys.exit('設定エラー：challenge_nos を指定してください（チャレンジ範囲がない場合は []）')
ACC = cfg.get('accepted_diffs', {})
ACC_FW_DIGIT = ACC.get('kanji_fullwidth_digits', False)          # 漢字：全角数字だけの差を許容
ACC_MEANING = ACC.get('goku_meaning_wording_label', '')          # 語句：意味の文言差を許容する場合のラベル
ACC_READING_WORDS = set(ACC.get('goku_reading_notation_words', []))  # 語句：読みの表記差だけを許容する語
norm = lambda s: re.sub(r'[\s]', '', s or '')
K = [r for r in list(csv.reader(open(os.path.join(OUT, '10_漢字_例文一覧.csv'), encoding='utf-8-sig')))[1:]]
T = [r for r in list(csv.reader(open(os.path.join(OUT, '11_漢字_解答箇所一覧.csv'), encoding='utf-8-sig')))[1:]]
G = [r for r in list(csv.reader(open(os.path.join(OUT, '20_語句_一覧.csv'), encoding='utf-8-sig')))[1:]]
Kmap = {(int(r[0]), int(r[1])): r for r in K}
Gby = collections.defaultdict(list)
for r in G: Gby[int(r[0])].append(r)
vf = os.path.join(CMP, 'verify_fixes.json')
ver = json.load(open(vf, encoding='utf-8')) if os.path.exists(vf) else {'goku_meanings': [], 'goku_extra': []}
vmean = {(x['no'], x['row']): x for x in ver['goku_meanings']}
vextra = {(x['no'], x['row']): x for x in ver['goku_extra']}
q_index = collections.defaultdict(list)
for r in K: q_index[norm(r[2])].append(f'No.{r[0]}-{r[1]}')

rows_no, rows_diff, rows_tr = [], [], []
for f in sorted(glob.glob(os.path.join(CMP, '[0-9][0-9].json'))):
    d = json.load(open(f, encoding='utf-8'))
    no = d['no']; k = d['kanji']; g = d['goku']
    kc = collections.Counter(); gc = collections.Counter()
    for it in k['items']:
        tb = it['textbook']
        if (no, it['n']) in Kmap and no not in REVIEW_NOS:
            tsv = Kmap[(no, it['n'])][2]; ref = f'No.{no}-{it["n"]}'
            st = '完全一致' if norm(tsv) == norm(tb) else '差あり'
            if st == '差あり' and ACC_FW_DIGIT and norm(tsv.translate(str.maketrans('０１２３４５６７８９', '0123456789'))) == norm(tb): st = '一致（数字の全角・半角のみ・記録のみ）'
        else:  # 復習回（TSVなし）：全No.から同じ例文を探す
            hits = q_index.get(norm(tb), [])
            tsv = Kmap[tuple(map(int, hits[0][3:].split('-')))][2] if hits else ''
            ref = '、'.join(hits); st = '既存TSVと完全一致（復習回）' if hits else '既存TSVになし'
        kc[st] += 1
        rows_tr.append([no, '漢字', k.get('heading', ''), it['n'], tb, '', st, ref])
        if st == '差あり' or st == '既存TSVになし':
            rows_diff.append([no, '漢字', it['n'], st, tb, ref, tsv, ''])
    trows = Gby.get(no, [])
    tw = {r[2]: r for r in trows}
    for it in g['items']:
        r = tw.get(it['word'])
        notes = []
        if not r:
            st = 'TSVに無し'
        else:
            if r[3] != it.get('reading', '').replace(' ', ''): notes.append(f'読み：教材「{it.get("reading","")}」TSV「{r[3]}」')
            if r[4] != it['heading']: notes.append(f'種類：教材「{it["heading"]}」TSV「{r[4]}」')
            vm = vmean.get((no, int(r[1]))) or vextra.get((no, int(r[1])))
            if vm and vm.get('diff') and (vm.get('match') != '完全一致'):
                if norm(vm.get('textbook_meaning')) != norm(r[5]):
                    notes.append(f'意味：教材「{vm.get("textbook_meaning")}」TSV「{r[5]}」')
            st = '完全一致' if not notes else '差あり'
            if notes and ACC_MEANING and all(n.startswith('意味：') for n in notes):
                st = f'一致（意味の文言差は{ACC_MEANING}で許容）'
            elif notes and all(n.startswith('読み：') for n in notes) and it['word'] in ACC_READING_WORDS:
                st = '一致（読みの表記差のみ・記録のみ）'
        gc[st] += 1
        rows_tr.append([no, '語句', '', it['heading'], it['word'], it.get('reading', ''), st, f'No.{no}-{r[1]}' if r else ''])
        if st != '完全一致':
            rows_diff.append([no, '語句', it['word'], st, it['word'], f'No.{no}-{r[1]}' if r else '', '', '／'.join(notes)])
    rows_no.append([no, d['pdf'], k.get('heading', ''), len(k['items']), sum(v for x, v in kc.items() if x not in ('差あり', '既存TSVになし')),
                    kc.get('差あり', 0) + kc.get('既存TSVになし', 0), len(g['items']), sum(v for x, v in gc.items() if x not in ('差あり', 'TSVに無し')), gc.get('差あり', 0) + gc.get('TSVに無し', 0)])

w = csv.writer(open(os.path.join(OUT, '30_教材照合_No別.csv'), 'w', encoding='utf-8-sig', newline=''))
w.writerow(['No.', '教材PDF', '漢字ページ見出し', '漢字_教材例文数', '漢字_一致', '漢字_差あり', '語句_教材語句数', '語句_一致', '語句_差あり'])
w.writerows(rows_no)
w = csv.writer(open(os.path.join(OUT, '31_教材照合_差分一覧.csv'), 'w', encoding='utf-8-sig', newline=''))
w.writerow(['No.', '区分', '番号/語句', '照合結果', '教材の表記', '対応するTSV行', 'TSVの問題文', '差の内容（語句）'])
w.writerows(rows_diff)
w = csv.writer(open(os.path.join(OUT, '32_教材書き起こし一覧.csv'), 'w', encoding='utf-8-sig', newline=''))
w.writerow(['No.', '区分', '教材ページ見出し', '番号/種類', '教材の表記（［］=傍線部）', '読み（語句）', '照合結果（修正後の元データと機械照合）', '対応するTSV行'])
w.writerows(rows_tr)

# ---------- 漢字の重複分析 ----------
def rng(no): return 'チャレンジ' if no in CHALLENGE else '通常'
plain = lambda s: s.replace('［', '').replace('］', '')
full_key = collections.defaultdict(list)     # 問題文（解答箇所つき）＋解答文が同じ
sent_key = collections.defaultdict(list)     # 文章（［］なし）が同じ
for r in K:
    id_ = f'No.{r[0]}-{r[1]}'
    full_key[(r[2], r[3])].append(id_)
    sent_key[plain(r[2])].append((id_, r[2]))
dup_rows = []
for (q, a), ids in full_key.items():
    if len(ids) > 1: dup_rows.append(['1_完全重複（問題文・解答箇所・正解がすべて同じ）', q, '、'.join(ids), len(ids), '／'.join(sorted({rng(int(i[3:].split('-')[0])) for i in ids}))])
for s, lst in sent_key.items():
    if len({q for _, q in lst}) > 1:
        dup_rows.append(['3_同じ例文で解答箇所が違う', ' ／ '.join(sorted({q for _, q in lst})), '、'.join(i for i, _ in lst), len(lst), '／'.join(sorted({rng(int(i[3:].split('-')[0])) for i, _ in lst}))])
ans_rows = collections.defaultdict(set)
for t in T: ans_rows[t[4]].add((int(t[0]), int(t[1])))
for ans, ids in sorted(ans_rows.items()):
    sents = {plain(Kmap[i][2]) for i in ids}
    if len(ids) > 1 and len(sents) > 1:
        dup_rows.append(['2_同じ漢字・熟語で例文が違う', ans, '、'.join(f'No.{a}-{b}' for a, b in sorted(ids)), len(ids), '／'.join(sorted({rng(a) for a, _ in ids}))])
yomi = collections.defaultdict(lambda: collections.defaultdict(set))
for t in T: yomi[t[3]][t[4]].add(f'No.{t[0]}-{t[1]}')
for y, d in sorted(yomi.items()):
    if len(d) > 1:
        dup_rows.append(['4_同じ読みで正解の漢字が違う', y, ' ／ '.join(f'{a}：{"、".join(sorted(ids))}' for a, ids in sorted(d.items())), sum(len(v) for v in d.values()), ''])
dup_rows.sort(key=lambda x: x[0])
w = csv.writer(open(os.path.join(OUT, '13_漢字_重複分析.csv'), 'w', encoding='utf-8-sig', newline=''))
w.writerow(['種類', '内容（例文・漢字・読み）', '該当する行', '件数', '範囲'])
w.writerows(dup_rows)

def cnt(pred):
    rows = [r for r in K if pred(int(r[0]))]
    uniq = {(r[2], r[3]) for r in rows}
    return len(rows), len(uniq), sum(int(r[4]) for r in rows), len({k for k in uniq})
res = []
# 範囲の見出しは、実際に元データがあるNo.から作る（TSVのない復習回は含まれない）。
# 照合データのある教材No.も含めて表示したい場合に備え、元データと照合データのNo.を合わせて使う。
ALLNOS = {int(r[0]) for r in K} | {int(os.path.basename(f)[:2]) for f in glob.glob(os.path.join(CMP, '[0-9][0-9].json'))}
NORMAL_NOS, CHAL_NOS = {n for n in ALLNOS if n not in CHALLENGE}, {n for n in ALLNOS if n in CHALLENGE}
unknown = (CHALLENGE - ALLNOS) if 'challenge_nos' in cfg else set()
if unknown: print(f'注意：challenge_nos に、元データ・照合データのどちらにもないNo.があります：{sorted(unknown)}')
for name, pred in ((f'通常範囲（{label(NORMAL_NOS)}）', lambda n: n not in CHALLENGE), (f'チャレンジ範囲（{label(CHAL_NOS)}）', lambda n: n in CHALLENGE), (f'全体（{label(ALLNOS)}）', lambda n: True)):
    rows = [r for r in K if pred(int(r[0]))]
    uniq = {}
    for r in rows: uniq.setdefault((r[2], r[3]), r)
    res.append([name, len(rows), len(uniq), len(rows) - len(uniq), sum(int(r[4]) for r in rows), sum(int(r[4]) for r in uniq.values())])
w = csv.writer(open(os.path.join(OUT, '14_漢字_範囲別件数.csv'), 'w', encoding='utf-8-sig', newline=''))
w.writerow(['出題区分', '例文数', '完全重複を除いた例文数', '完全重複で除かれる例文数', '解答箇所数', '完全重複を除いた解答箇所数'])
w.writerows(res)

# ---------- 語句の重複 ----------
gw = collections.defaultdict(list)
for r in G: gw[r[2]].append(r)
w = csv.writer(open(os.path.join(OUT, '21_語句_重複語句.csv'), 'w', encoding='utf-8-sig', newline=''))
w.writerow(['語句', 'No.', '行', '分類（タグ）', '読み', '意味', '例文', '仲間', '同じ回に掲載されているほかの語句'])
gd = []
for word, lst in gw.items():
    if len(lst) > 1:
        for r in lst:
            others = '、'.join(f'{x[2]}（{x[4]}）' for x in Gby[int(r[0])] if x[2] != word)
            w.writerow([word, r[0], r[1], r[4], r[3], r[5], r[6], r[7], others]); gd.append((word, r[0]))

summary = dict(kanji_range=res, dup_type_counts=dict(collections.Counter(x[0] for x in dup_rows)),
               diff_count=collections.Counter(x[1] for x in rows_diff), goku_dups=gd)
json.dump(summary, open(os.path.join(OUT, 'recheck_summary.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=list)
print(json.dumps(summary, ensure_ascii=False, default=list))
for r in rows_diff: print(r)
