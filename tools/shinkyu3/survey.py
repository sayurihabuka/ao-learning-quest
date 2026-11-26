"""Anki用TSV（元データ）の読み取り専用調査スクリプト。
元データには一切書き込まない。出力は第2引数のディレクトリにのみ書く。
usage: python3 -I survey.py <Anki用データ dir> <out dir>
"""
import sys, os, re, csv, io, json, hashlib, collections, unicodedata, datetime

SRC, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
NO_RE = re.compile(r'ベーシック_(\d{3})')
SPAN_RE = re.compile(r'<span class="b-line">(.*?)</span>|<b><u>(.*?)</u></b>')


def norm_markup(s):
    """壊れたタグ・全角引用符を補正して解析可能にする（元データは変更しない）"""
    s = re.sub(r'</b(?!>)', '</b>', s)
    s = s.replace('“', '"').replace('”', '"')
    return s


def markup_problems(s):
    out = []
    if re.search(r'</b(?!>)', s): out.append('閉じタグ</b>が壊れている')
    if '“' in s or '”' in s: out.append('class属性に全角引用符')
    return out


def targets(s):
    return [a or b for a, b in SPAN_RE.findall(norm_markup(s))]


def mark_plain(s, l='［', r='］'):
    return SPAN_RE.sub(lambda m: l + (m.group(1) if m.group(1) is not None else m.group(2)) + r, norm_markup(s))


def notation(s):
    return 'span' if 'b-line' in s else 'b+u' if '<b><u>' in s else 'なし'
TAG_RE = re.compile(r'<[^>]+>')
KATA = re.compile(r'^[゠-ヿー]+$')
HIRA = re.compile(r'^[぀-ゟー]+$')
KANJI_CH = re.compile(r'[一-鿿㐀-䶿々]')


def jst_now():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).strftime('%Y-%m-%d %H:%M:%S JST')


def read_rows(path):
    t = open(path, encoding='utf-8-sig').read()
    return list(csv.reader(io.StringIO(t), delimiter='\t'))


def file_info(path):
    b = open(path, 'rb').read()
    crlf = b.count(b'\r\n'); lf = b.count(b'\n') - crlf; cr = b.count(b'\r') - crlf
    try:
        b.decode('utf-8'); enc = 'UTF-8'
    except UnicodeDecodeError:
        enc = 'UTF-8以外'
    eol = 'CRLF' if crlf and not lf else 'LF' if lf and not crlf else ('混在' if crlf or lf else 'なし')
    if cr: eol += '+CR'
    st = os.stat(path)
    return dict(sha256=hashlib.sha256(b).hexdigest(), bytes=len(b), encoding=enc,
                bom='あり' if b.startswith(b'\xef\xbb\xbf') else 'なし', eol=eol,
                final_newline='あり' if b.endswith(b'\n') else 'なし',
                mtime=datetime.datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d %H:%M'))


def odd_chars(s):
    """表記ゆれ・照合事故の原因になる文字を検出"""
    found = []
    for ch in s:
        cp = ord(ch)
        if 0x2F00 <= cp <= 0x2FDF or 0x2E80 <= cp <= 0x2EFF: found.append(f'康熙部首等 {ch}(U+{cp:04X})')
        elif 0xF900 <= cp <= 0xFAFF: found.append(f'互換漢字 {ch}(U+{cp:04X})')
        elif ch in ' ​‌‍﻿　': found.append(f'特殊空白 U+{cp:04X}')
        elif 0xFF01 <= cp <= 0xFF5E and ch not in '（）！？：／・，．＜＞': found.append(f'全角英数記号 {ch}')
        elif 0xFF61 <= cp <= 0xFF9F: found.append(f'半角カナ {ch}')
    if s != s.strip(): found.append('前後に空白')
    return found


# ---------- ファイル分類 ----------
inventory = []
mains = {'漢字': {}, '語句': {}}
for cat in ['漢字', '語句']:
    base = os.path.join(SRC, cat)
    for root, dirs, files in os.walk(base):
        for f in sorted(files):
            if f == '.DS_Store': continue
            p = os.path.join(root, f); rel = os.path.relpath(p, SRC)
            sub = os.path.relpath(root, base)
            m = NO_RE.search(unicodedata.normalize('NFC', f))
            nfd_name = unicodedata.normalize('NFC', f) != f
            if sub == '.' and f.endswith('.tsv') and m and '追加' not in unicodedata.normalize('NFC', f):
                role = '正本（集計対象）'
            elif sub == '.':
                role = '補助資料（集計対象外）'
            elif sub.startswith('old'):
                role = 'old（集計対象外）'
            else:
                role = 'ゴミ箱（集計対象外）'
            info = file_info(p)
            rows = None
            if f.endswith('.tsv'):
                rows = read_rows(p)
                info['rows'] = len(rows)
                info['cols'] = '/'.join(str(k) for k in sorted({len(r) for r in rows}))
            else:
                info['rows'] = ''; info['cols'] = ''
            no = int(m.group(1)) if m else ''
            info['nfd'] = '濁点分離（NFD）' if nfd_name else ''
            inventory.append(dict(category=cat, no=no, role=role, path=unicodedata.normalize('NFC', rel), rawpath=rel, **info))
            if role.startswith('正本'):
                mains[cat].setdefault(no, []).append((unicodedata.normalize('NFC', rel), rows))

# 同一No.の正本候補が複数ないか
ambiguous = {cat: {no: [r for r, _ in v] for no, v in d.items() if len(v) > 1} for cat, d in mains.items()}

with open(os.path.join(OUT, '00_調査対象ファイル一覧.csv'), 'w', encoding='utf-8-sig', newline='') as fp:
    w = csv.writer(fp)
    w.writerow(['区分', 'No.', '扱い', 'パス（Anki用データ/からの相対）', '行数', '列数', '文字コード', 'BOM', '改行', '末尾改行', 'バイト数', '更新日時', 'ファイル名の文字表現', 'SHA-256'])
    for x in inventory:
        w.writerow([x['category'], x['no'], x['role'], x['path'], x['rows'], x['cols'], x['encoding'], x['bom'], x['eol'], x['final_newline'], x['bytes'], x['mtime'], x['nfd'], x['sha256']])

# ---------- 漢字 ----------
k_rows, k_targets, k_issues = [], [], []
for no in sorted(mains['漢字']):
    rel, rows = mains['漢字'][no][0]
    for i, r in enumerate(rows, 1):
        q, a, tag = (r + ['', '', ''])[:3]
        qt, at = targets(q), targets(a)
        other_tags = set(TAG_RE.findall(SPAN_RE.sub('', norm_markup(q)) + SPAN_RE.sub('', norm_markup(a))))
        q_outside, a_outside = SPAN_RE.sub('＿', norm_markup(q)), SPAN_RE.sub('＿', norm_markup(a))
        issues = [f'{side}: {p}' for side, s_ in (('問題文', q), ('解答文', a)) for p in markup_problems(s_)]
        if notation(q) != notation(a): issues.append(f'問題文と解答文で記法が違う（{notation(q)}/{notation(a)}）')
        if not qt: issues.append('問題文に解答箇所（span）がない')
        if len(qt) != len(at): issues.append(f'解答箇所数が不一致（問題{len(qt)}・解答{len(at)}）')
        if q_outside != a_outside: issues.append('解答箇所以外の文章が問題文と解答文で異なる')
        if other_tags: issues.append('span以外のHTMLタグ: ' + ' '.join(sorted(other_tags)))
        for oc in odd_chars(q) + odd_chars(a): issues.append('文字: ' + oc)
        for j, (yomi, ans) in enumerate(zip(qt, at), 1):
            kind = 'カタカナ（音読み）' if KATA.match(yomi) else 'ひらがな（訓読み）' if HIRA.match(yomi) else '混在・その他'
            t_issues = []
            if not KANJI_CH.search(ans): t_issues.append('解答に漢字がない')
            if yomi == ans: t_issues.append('問題と解答が同一')
            if kind == '混在・その他': t_issues.append('読みがカタカナ/ひらがなのみではない')
            okuri = ''.join(ch for ch in ans if not KANJI_CH.search(ch))
            k_targets.append(dict(no=no, row=i, idx=j, yomi=yomi, ans=ans, kind=kind, okuri=okuri,
                                  kanji=''.join(KANJI_CH.findall(ans)), issues='；'.join(t_issues)))
            if t_issues: issues.append(f'箇所{j}「{yomi}→{ans}」: ' + '・'.join(t_issues))
        plain_q = mark_plain(q); plain_a = mark_plain(a)
        k_rows.append(dict(no=no, row=i, q=plain_q, a=plain_a, n=len(qt), tag=tag, issues='；'.join(issues), file=rel, notation=notation(q)))
        if issues: k_issues.append((no, i, issues))

# 重複
sent_dup = collections.defaultdict(list)
for x in k_rows: sent_dup[x['q']].append(f"No.{x['no']}-{x['row']}")
ans_dup = collections.defaultdict(list)
for t in k_targets: ans_dup[t['ans']].append(f"No.{t['no']}-{t['row']}")
pair_dup = collections.defaultdict(set)
for t in k_targets: pair_dup[t['ans']].add(t['yomi'])
kanji_freq = collections.Counter()
kanji_nos = collections.defaultdict(set)
for t in k_targets:
    for ch in set(t['kanji']):
        kanji_freq[ch] += 1; kanji_nos[ch].add(t['no'])
yomi_multi = collections.defaultdict(set)
for t in k_targets: yomi_multi[t['yomi']].add(t['ans'])

with open(os.path.join(OUT, '10_漢字_例文一覧.csv'), 'w', encoding='utf-8-sig', newline='') as fp:
    w = csv.writer(fp)
    w.writerow(['No.', '行', '問題文（［］=解答箇所）', '解答文', '解答箇所数', '記法', 'タグ', '同一例文の出現', '要確認'])
    for x in k_rows:
        d = sent_dup[x['q']]
        w.writerow([x['no'], x['row'], x['q'], x['a'], x['n'], x['notation'], x['tag'], '、'.join(d) if len(d) > 1 else '', x['issues']])
with open(os.path.join(OUT, '11_漢字_解答箇所一覧.csv'), 'w', encoding='utf-8-sig', newline='') as fp:
    w = csv.writer(fp)
    w.writerow(['No.', '行', '箇所', '問題の表記', '解答', '読みの種類', '解答中の漢字', '送り仮名等（漢字以外）', '同一解答の出現', '同じ読みで別の解答', '要確認'])
    for t in k_targets:
        d = ans_dup[t['ans']]
        other = sorted(yomi_multi[t['yomi']] - {t['ans']})
        w.writerow([t['no'], t['row'], t['idx'], t['yomi'], t['ans'], t['kind'], t['kanji'], t['okuri'],
                    '、'.join(d) if len(d) > 1 else '', '、'.join(other), t['issues']])
with open(os.path.join(OUT, '12_漢字_出現漢字一覧.csv'), 'w', encoding='utf-8-sig', newline='') as fp:
    w = csv.writer(fp)
    w.writerow(['漢字', '解答箇所での出現回数', '出現No.'])
    for ch, c in sorted(kanji_freq.items(), key=lambda x: (-x[1], x[0])):
        w.writerow([ch, c, '、'.join(str(n) for n in sorted(kanji_nos[ch]))])

# ---------- 語句 ----------
g_rows, g_issues = [], []
for no in sorted(mains['語句']):
    rel, rows = mains['語句'][no][0]
    for i, r in enumerate(rows, 1):
        front, back, tag = (r + ['', '', ''])[:3]
        issues = []
        meaning = front
        if front.startswith('【意味】'): meaning = front[len('【意味】'):]
        else: issues.append('表面が【意味】で始まらない')
        parts = back.split('<br>')
        word = parts[0] if parts else ''
        reading = ''; ex = ''; nakama = ''; other = []
        for p in parts[1:]:
            if re.match(r'^[（(].*[）)]$', p): reading = p.strip('（）()')
            elif p.startswith('【例】'): ex = p[len('【例】'):]
            elif p.startswith('【仲間】'): nakama = p[len('【仲間】'):]
            else: other.append(p)
        if not reading: issues.append('読みがない')
        if not ex: issues.append('【例】がない')
        if not nakama: issues.append('【仲間】がない')
        if other: issues.append('想定外の要素: ' + ' / '.join(other))
        tags_in = set(TAG_RE.findall(front + back)) - {'<br>'}
        if tags_in: issues.append('<br>以外のHTMLタグ: ' + ' '.join(sorted(tags_in)))
        for oc in odd_chars(front) + odd_chars(back): issues.append('文字: ' + oc)
        # 例文に語句がそのまま含まれるか（活用で変わる場合は語幹で判定）
        ex_check = ''
        if ex:
            if word in ex: ex_check = '完全一致'
            else:
                stem = word[:-1] if len(word) > 2 else word
                ex_check = '語幹一致（活用形の可能性）' if stem in ex else '不一致（要確認）'
                if ex_check.startswith('不一致'): issues.append('例文に語句がそのまま含まれない')
        kind = tag.replace('小3 ', '')
        if kind == '四字熟語' and len(word) != 4: issues.append('四字熟語タグだが4文字ではない')
        if kind == '語句': issues.append('タグが「語句」（他と異なる分類）')
        onoma = bool(re.search(r'([぀-ヿ]{2})\1', word))
        g_rows.append(dict(no=no, row=i, word=word, reading=reading, kind=kind, meaning=meaning, ex=ex,
                           nakama=nakama, ex_check=ex_check, onoma='候補' if onoma else '', issues='；'.join(issues), file=rel))
        if issues: g_issues.append((no, i, word, issues))

word_dup = collections.defaultdict(list)
for x in g_rows: word_dup[x['word']].append(x)
with open(os.path.join(OUT, '20_語句_一覧.csv'), 'w', encoding='utf-8-sig', newline='') as fp:
    w = csv.writer(fp)
    w.writerow(['No.', '行', '語句', '読み', '種類（Ankiタグ）', '意味', '例文', '仲間', '例文中の語句', '擬声語・擬態語の候補', '同一語句の出現', '要確認'])
    for x in g_rows:
        d = word_dup[x['word']]
        w.writerow([x['no'], x['row'], x['word'], x['reading'], x['kind'], x['meaning'], x['ex'], x['nakama'],
                    x['ex_check'], x['onoma'], '、'.join(f"No.{y['no']}-{y['row']}" for y in d) if len(d) > 1 else '', x['issues']])

# ---------- No.別件数 ----------
with open(os.path.join(OUT, '01_No別件数.csv'), 'w', encoding='utf-8-sig', newline='') as fp:
    w = csv.writer(fp)
    w.writerow(['No.', '漢字_正本ファイル', '漢字_例文数', '漢字_解答箇所数', '語句_正本ファイル', '語句_語句数', '四字熟語', 'ことわざ', '慣用句', 'その他タグ'])
    for no in range(1, 38):
        kf = mains['漢字'].get(no); gf = mains['語句'].get(no)
        kr = [x for x in k_rows if x['no'] == no]; gr = [x for x in g_rows if x['no'] == no]
        kc = collections.Counter(x['kind'] for x in gr)
        w.writerow([no, os.path.basename(kf[0][0]) if kf else '（なし）', len(kr) if kf else '', sum(x['n'] for x in kr) if kf else '',
                    os.path.basename(gf[0][0]) if gf else '（なし）', len(gr) if gf else '',
                    kc.get('四字熟語', 0) if gf else '', kc.get('ことわざ', 0) if gf else '', kc.get('慣用句', 0) if gf else '',
                    sum(v for k, v in kc.items() if k not in ('四字熟語', 'ことわざ', '慣用句')) if gf else ''])

# ---------- 補助資料・old・ゴミ箱の突き合わせ ----------
main_k_q = {TAG_RE.sub('', x['a'].replace('［', '').replace('］', '')): f"No.{x['no']}-{x['row']}" for x in k_rows}
main_g_w = collections.defaultdict(list)
for x in g_rows: main_g_w[x['word']].append(f"No.{x['no']}-{x['row']}")
aux = []
for x in inventory:
    if x['role'].startswith('正本') or not x['path'].endswith('.tsv'): continue
    rows = read_rows(os.path.join(SRC, x['path']))
    matched, unmatched = [], []
    for r in rows:
        if 'b-line' in r[0] or '<b><u>' in r[0] or 'b-line' in r[1] or '<b><u>' in r[1]:
            keys = [TAG_RE.sub('', norm_markup(c)) for c in r[:2]]
            hit = next((main_k_q[k] for k in keys if k in main_k_q), None)
            (matched if hit else unmatched).append(hit or keys[1])
        else:
            wd = r[1].split('<br>')[0]
            (matched if wd in main_g_w else unmatched).append(','.join(main_g_w.get(wd, [])) or wd)
    aux.append(dict(path=x['path'], role=x['role'], rows=len(rows), matched=len(matched), unmatched=unmatched,
                    matched_nos=sorted({int(re.search(r'No\.(\d+)', m).group(1)) for m in matched if re.search(r'No\.(\d+)', m)})))

summary = dict(
    surveyed_at=jst_now(),
    ambiguous=ambiguous,
    kanji=dict(files=len(mains['漢字']), nos=sorted(mains['漢字']), sentences=len(k_rows), targets=len(k_targets),
               per_sentence=dict(collections.Counter(x['n'] for x in k_rows)),
               kinds=dict(collections.Counter(t['kind'] for t in k_targets)),
               unique_answers=len(ans_dup), unique_kanji=len(kanji_freq),
               dup_sentences={k: v for k, v in sent_dup.items() if len(v) > 1},
               dup_answers={k: v for k, v in ans_dup.items() if len(v) > 1},
               same_yomi_diff_ans={k: sorted(v) for k, v in yomi_multi.items() if len(v) > 1},
               issues=k_issues),
    goku=dict(files=len(mains['語句']), nos=sorted(mains['語句']), entries=len(g_rows), unique_words=len(word_dup),
              kinds=dict(collections.Counter(x['kind'] for x in g_rows)),
              dup_words={k: [(y['no'], y['row'], y['meaning']) for y in v] for k, v in word_dup.items() if len(v) > 1},
              ex_check=dict(collections.Counter(x['ex_check'] for x in g_rows)),
              onoma=[(x['no'], x['word']) for x in g_rows if x['onoma']],
              nakama_seps=dict(collections.Counter(s for x in g_rows for s in re.findall(r'[／・、,/]', x['nakama']))),
              issues=g_issues),
    aux=aux,
    format=dict(
        kanji_bom=dict(collections.Counter(x['bom'] for x in inventory if x['category'] == '漢字' and x['role'].startswith('正本'))),
        kanji_eol=dict(collections.Counter(x['eol'] for x in inventory if x['category'] == '漢字' and x['role'].startswith('正本'))),
        goku_bom=dict(collections.Counter(x['bom'] for x in inventory if x['category'] == '語句' and x['role'].startswith('正本'))),
        goku_eol=dict(collections.Counter(x['eol'] for x in inventory if x['category'] == '語句' and x['role'].startswith('正本'))),
    ),
)
json.dump(summary, open(os.path.join(OUT, 'summary.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in summary.items() if k != 'aux'}, ensure_ascii=False)[:200])
