"""語句問題（小3進級テスト対策）の機械的検証・匿名比較で共通に使う処理。

- 設定ファイルの読み込み
- 元データ（Anki用語句TSV）の正本の読み込み
- 作問データ（Markdown）の解析
- rubyタグの解析
- 学年別漢字配当表の読み込み

データ・パスはすべて設定ファイルで渡す（このファイルに個人環境のパスや教材の内容は書かない）。
"""
import csv, io, json, os, re, hashlib, unicodedata, datetime

# 検証結果の区分（語句問題比較・採用ルール 5-5 に、未検証の内訳を加えたもの）
OK, NG, CHECK, UNV_REVIEW, UNV, NA = 'OK', 'NG', '要確認', '未検証（国語レビュー対象）', '未検証', '対象外'
RESULT_ORDER = [NG, CHECK, UNV_REVIEW, UNV, OK, NA]

NO_RE = re.compile(r'ベーシック_(\d{3})')
PROBLEM_FILE_RE = re.compile(r'語句作問_No(\d{3})\.md')
CATEGORIES = ['四字熟語', 'ことわざ', '慣用句']


def nfc(s):
    return unicodedata.normalize('NFC', s)


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(path):
    with open(path, 'rb') as f:
        return sha256_bytes(f.read())


def jst_now():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).strftime('%Y-%m-%d %H:%M:%S JST')


def parse_nos(spec):
    """'1-5' や '1,3,5' を教材No.の集合にする"""
    nos = set()
    for part in str(spec).split(','):
        part = part.strip()
        if not part:
            continue
        if '-' in part:
            a, b = part.split('-', 1)
            nos.update(range(int(a), int(b) + 1))
        else:
            nos.add(int(part))
    return sorted(nos)


# ---------------------------------------------------------------- 設定

def load_config(path):
    with open(path, encoding='utf-8') as f:
        cfg = json.load(f)
    base = os.path.dirname(os.path.abspath(path))

    def resolve(p):
        return p if os.path.isabs(p) else os.path.normpath(os.path.join(base, p))

    for k in ['anki_goku_dir', 'kanji_table', 'output_dir', 'compare_dir']:
        if k not in cfg:
            raise SystemExit(f'設定エラー：{k} がありません')
        cfg[k] = resolve(cfg[k])
    if not cfg.get('authors') or len(cfg['authors']) != 2:
        raise SystemExit('設定エラー：authors には作問担当者を2人分指定してください')
    for a in cfg['authors']:
        a['dir'] = resolve(a['dir'])
    for k in ['approved_versions', 'duplicate_policy', 'leak_patterns']:
        if k not in cfg:
            raise SystemExit(f'設定エラー：{k} がありません')
    cfg['_path'] = os.path.abspath(path)
    return cfg


# ---------------------------------------------------------------- 元データ

def list_canonical_tsv(goku_dir):
    """語句フォルダ直下の、No.付きTSVを正本とする（D-15、survey.py と同じ判定）。
    戻り値：{no: [(NFCのファイル名, 実際のパス)]}"""
    found = {}
    for f in sorted(os.listdir(goku_dir)):
        p = os.path.join(goku_dir, f)
        if not os.path.isfile(p):
            continue
        n = nfc(f)
        m = NO_RE.search(n)
        if n.endswith('.tsv') and m and '追加' not in n:
            found.setdefault(int(m.group(1)), []).append((n, p))
    return found


def parse_source_row(no, row_no, r):
    front, back, tag = (r + ['', '', ''])[:3]
    meaning = front[len('【意味】'):] if front.startswith('【意味】') else front
    parts = back.split('<br>')
    word = parts[0] if parts else ''
    reading = ex = nakama = ''
    for p in parts[1:]:
        if re.match(r'^[（(].*[）)]$', p):
            reading = p.strip('（）()')
        elif p.startswith('【例】'):
            ex = p[len('【例】'):]
        elif p.startswith('【仲間】'):
            nakama = p[len('【仲間】'):]
    return dict(no=no, row=row_no, word=word, reading=reading, category=tag.replace('小3 ', '').strip(),
                meaning=meaning, example=ex, nakama=nakama, raw_front=front, raw_back=back, raw_tag=tag)


def load_source(goku_dir):
    """正本TSVをすべて読む。戻り値：{no: {'file','path','sha256','rows':[...]}}、正本が一意でない場合は例外"""
    found = list_canonical_tsv(goku_dir)
    amb = {no: [n for n, _ in v] for no, v in found.items() if len(v) > 1}
    if amb:
        raise SystemExit(f'中断：同じNo.の正本候補が複数あります：{amb}')
    src = {}
    for no, [(name, path)] in found.items():
        b = open(path, 'rb').read()
        t = b.decode('utf-8-sig')
        rows = [r for r in csv.reader(io.StringIO(t), delimiter='\t')]
        src[no] = dict(file=name, path=path, sha256=sha256_bytes(b),
                       rows=[parse_source_row(no, i, r) for i, r in enumerate(rows, 1)])
    return src


def find_duplicates(src):
    """全正本TSVから、複数のNo.に出てくる語句を探す。戻り値：{語句: [(no, row, category)]}"""
    occ = {}
    for no in sorted(src):
        for r in src[no]['rows']:
            occ.setdefault(r['word'], []).append((no, r['row'], r['category']))
    return {w: v for w, v in occ.items() if len({x[0] for x in v}) > 1}


# ---------------------------------------------------------------- 学年別漢字配当表

def load_kanji_table(path):
    """TSV：学年<TAB>漢字（1字ずつ、または1行に連続）。'#' で始まる行はコメント。戻り値：{漢字: 学年}"""
    table = {}
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.rstrip('\n')
            if not line or line.startswith('#'):
                continue
            g, chars = line.split('\t', 1)
            for c in chars.strip():
                if c in table:
                    raise SystemExit(f'配当表エラー：{c} が複数の学年にあります')
                table[c] = int(g)
    return table


def is_kanji(c):
    o = ord(c)
    return 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or 0xF900 <= o <= 0xFAFF or 0x20000 <= o <= 0x2FA1F


# ---------------------------------------------------------------- ruby

TAG_RE = re.compile(r'<\s*(/?)\s*([A-Za-z][A-Za-z0-9]*)([^>]*)>')
KANA_RE = re.compile(r'^[ぁ-ゟ゠-ヿー]+$')


def parse_ruby(text):
    """rubyタグを解析する。
    戻り値：(segments, errors, warnings)
      segments: [('text', s)] または [('ruby', 親文字, 読み)]
      errors: 構造の誤り（NG）、warnings: 要確認"""
    segs, errors, warnings = [], [], []
    pos = 0
    state = 'out'  # out / base / rt / after_rt
    base = rt = ''
    for m in TAG_RE.finditer(text):
        chunk = text[pos:m.start()]
        pos = m.end()
        closing, name, attrs = m.group(1) == '/', m.group(2).lower(), m.group(3).strip()
        if state == 'out':
            if chunk:
                segs.append(('text', chunk))
        elif state == 'base':
            base += chunk
        elif state == 'rt':
            rt += chunk
        elif state == 'after_rt':
            if chunk.strip():
                errors.append(f'rtの後に文字があります：{chunk}')
        if name not in ('ruby', 'rt'):
            errors.append(f'許可されていないHTMLタグ：<{m.group(1)}{name}>')
            continue
        if attrs:
            errors.append(f'タグに属性があります：{m.group(0)}')
        if name == 'ruby' and not closing:
            if state != 'out':
                errors.append('rubyタグが入れ子になっています')
                continue
            state, base, rt = 'base', '', ''
        elif name == 'rt' and not closing:
            if state == 'base':
                state = 'rt'
            elif state == 'after_rt':
                errors.append('1つのrubyに複数のrtがあります')
                state = 'rt'
            else:
                errors.append('ruby の外に rt があります')
        elif name == 'rt' and closing:
            if state != 'rt':
                errors.append('対応しない </rt> があります')
            else:
                state = 'after_rt'
        elif name == 'ruby' and closing:
            if state == 'after_rt':
                if not base.strip():
                    errors.append('親文字が空のrubyがあります')
                if not rt.strip():
                    errors.append(f'読みが空のrubyがあります（親文字：{base}）')
                elif not KANA_RE.match(rt):
                    warnings.append(f'読みにかな以外の文字があります：{base}（{rt}）')
                if '<' in base or '<' in rt:
                    errors.append('ruby の中にタグがあります')
                segs.append(('ruby', base, rt))
            elif state == 'base':
                errors.append(f'rt のない ruby があります（親文字：{base}）')
                segs.append(('text', base))
            else:
                errors.append('対応しない </ruby> があります')
            state = 'out'
    rest = text[pos:]
    if state != 'out':
        errors.append('閉じられていない ruby / rt があります')
    elif rest:
        segs.append(('text', rest))
    if re.search(r'[<>]', ''.join(s[1] for s in segs if s[0] == 'text')):
        errors.append('タグとして解釈できない < または > があります')
    return segs, errors, warnings


def ruby_plain(text):
    """読み（rt）を除き、親文字を残した本文"""
    segs, _, _ = parse_ruby(text)
    return ''.join(s[1] for s in segs)


def ruby_spans(text):
    """親文字を残した本文と、ruby の範囲 [(start, end, 読み)] を返す"""
    segs, _, _ = parse_ruby(text)
    plain, spans = '', []
    for s in segs:
        if s[0] == 'ruby':
            spans.append((len(plain), len(plain) + len(s[1]), s[2]))
        plain += s[1]
    return plain, spans


# ---------------------------------------------------------------- 作問データ（Markdown）

HEADING_RE = re.compile(r'^(#{1,6}) (.+?)\s*$', re.M)


def split_sections(text):
    """見出しで区切る。戻り値：[{level, title, line, own(次の見出しまで), full(下位の見出しを含む)}]"""
    hs = [(m.start(), m.end(), len(m.group(1)), m.group(2)) for m in HEADING_RE.finditer(text)]
    out = []
    for i, (s, e, lv, title) in enumerate(hs):
        nxt_any = hs[i + 1][0] if i + 1 < len(hs) else len(text)
        nxt_same = len(text)
        for s2, _, lv2, _ in hs[i + 1:]:
            if lv2 <= lv:
                nxt_same = s2
                break
        out.append(dict(level=lv, title=title, line=text.count('\n', 0, s) + 1,
                        own=text[e:nxt_any].strip('\n'), full=text[e:nxt_same].strip('\n')))
    return out


def kv_lines(text):
    """'- 項目：値' の行を辞書と順序付きリストにする"""
    pairs = re.findall(r'^- ([^：\n]+)：(.*)$', text, re.M)
    return dict(pairs), pairs


def md_table(text):
    rows = [l for l in text.splitlines() if l.startswith('|')]
    if len(rows) < 2:
        return []
    head = [c.strip() for c in rows[0].strip('|').split('|')]
    out = []
    for l in rows[2:]:
        cells = [c.strip() for c in l.strip('|').split('|')]
        out.append(dict(zip(head, cells)))
    return out


def child(sections, parent_idx, title, level):
    """parent_idx の見出しの下で、指定した見出しを探す"""
    plv = sections[parent_idx]['level']
    for s in sections[parent_idx + 1:]:
        if s['level'] <= plv:
            break
        if s['level'] == level and s['title'] == title:
            return s
    return None


def issue_blocks(section):
    """「元データの不備」「作問上の確認事項」などの欄を、#### 確認事項NN ごとに分ける"""
    if section is None:
        return None
    body = section['full'].strip()
    if body == 'なし':
        return []
    parts = re.split(r'^#### ', body, flags=re.M)
    blocks = []
    pre = parts[0].strip()
    if pre and pre != 'なし':
        blocks.append(dict(title='', raw=pre, kv=kv_lines(pre)[0]))
    for p in parts[1:]:
        title, _, rest = p.partition('\n')
        blocks.append(dict(title=title.strip(), raw=('#### ' + p).strip(), kv=kv_lines(rest)[0]))
    return blocks


def parse_problem_file(path, author):
    """作問データ1ファイルを解析する。構造が想定と違う場合も、可能な範囲で読み取り、
    parse_errors に記録する（推測で補わない）。"""
    b = open(path, 'rb').read()
    info = dict(path=path, author=author, file=nfc(os.path.basename(path)), sha256=sha256_bytes(b), bytes=len(b),
                bom=b.startswith(b'\xef\xbb\xbf'), crlf=b.count(b'\r\n'), parse_errors=[])
    m = PROBLEM_FILE_RE.fullmatch(info['file'])
    info['no'] = int(m.group(1)) if m else None
    try:
        t = b.decode('utf-8-sig')
        info['utf8'] = True
    except UnicodeDecodeError:
        info['utf8'] = False
        info['parse_errors'].append('UTF-8として読めません')
        return info
    t = t.replace('\r\n', '\n')
    info['text'] = t
    info['code_fence'] = t.count('```')
    secs = split_sections(t)
    info['headings'] = [(s['level'], s['title']) for s in secs]

    def top(title):
        for i, s in enumerate(secs):
            if s['level'] == 2 and s['title'] == title:
                return i, s
        return None, None

    _, s = top('基本情報')
    info['meta'] = kv_lines(s['own'])[0] if s else {}
    _, s = top('元データ確認')
    info['source_table'] = md_table(s['own']) if s else []
    _, s = top('語句同士の関係性')
    info['relations'] = s['full'] if s else None
    _, s = top('出題形式の振り分け')
    info['format_table'] = md_table(s['own']) if s else []
    probs = []
    for q in range(1, 7):
        i, s = top(f'問題{q:02d}')
        if s is None:
            continue
        p = dict(num=q, meta=kv_lines(s['own'])[0], fields={}, raw=s['full'])
        for f in ['問題文', '選択肢', '正解', '学習者向け解説', '選択肢の検証']:
            c = child(secs, i, f, 3)
            p['fields'][f] = c['full'] if c else None
        ch = p['fields']['選択肢'] or ''
        p['choices'] = re.findall(r'^- ([アイウ])．(.*)$', ch, re.M)
        p['choice_other_lines'] = [l for l in ch.splitlines() if l.strip() and not re.match(r'^- [アイウ]．', l)]
        vr = p['fields']['選択肢の検証'] or ''
        p['verifications'] = re.findall(r'^- ([アイウ])：(正解|誤答)。(.*)$', vr, re.M)
        p['verification_other_lines'] = [l for l in vr.splitlines() if l.strip() and not re.match(r'^- [アイウ]：(正解|誤答)。', l)]
        probs.append(p)
    info['problems'] = probs
    _, s = top('重複語句の管理')
    info['duplicate_raw'] = s['full'] if s else None
    if s and s['full'].strip() != '該当なし':
        blocks = re.split(r'(?=^- 語句：)', s['full'], flags=re.M)
        info['duplicate_blocks'] = [kv_lines(x)[0] for x in blocks if x.strip().startswith('- 語句：')]
    else:
        info['duplicate_blocks'] = []
    i, s = top('自己検証')
    info['selfcheck_counts'] = {}
    info['selfcheck_quality'] = []
    if s:
        c = child(secs, i, '件数・構成', 3)
        if c:
            info['selfcheck_counts'] = kv_lines(c['full'])[0]
        c = child(secs, i, '品質確認', 3)
        if c:
            info['selfcheck_quality'] = md_table(c['full'])
    i, s = top('確認事項・改善提案')
    info['issues_source'] = info['issues_qa'] = info['proposals'] = None
    if s:
        info['issues_source'] = issue_blocks(child(secs, i, '元データの不備', 3))
        info['issues_qa'] = issue_blocks(child(secs, i, '作問上の確認事項', 3))
        info['proposals'] = issue_blocks(child(secs, i, '作問ルールの改善提案', 3))
    return info


def find_problem_files(author_dir):
    """作問データフォルダから、本番作問データ（語句作問_NoNNN.md）だけを返す。それ以外は除外して報告用に返す"""
    files, skipped = {}, []
    for f in sorted(os.listdir(author_dir)):
        p = os.path.join(author_dir, f)
        if not os.path.isfile(p) or f.startswith('.'):
            continue
        m = PROBLEM_FILE_RE.fullmatch(nfc(f))
        if m:
            files[int(m.group(1))] = p
        else:
            skipped.append(nfc(f))
    return files, skipped
