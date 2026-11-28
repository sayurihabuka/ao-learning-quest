"""修正版の機械的検証。入力は読み取り専用、結果は検証キー別に保存する。"""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import re
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import goku_common as C
from goku_compare import read_map
from goku_validate import REVIEW_ONLY, SENT_END, STD_COMPOSITION

FIELDS = ('問題文', '選択肢', '正解', '語句の意味', '学習者向け解説')
COMPARE_FIELDS = ('問題文', '選択肢', '正解', '学習者向け解説')
DUPLICATES = {'足が出る': {1: 'A', 33: 'B'}, '弱り目にたたり目': {8: 'A', 28: 'A'},
              '油を売る': {15: 'A', 25: 'B'}}
GROUPS = ('元データ照合', '問題構造', '意味・解説', 'ふりがな', '採用判断照合', '重複語句')
KEY_PATTERN = r'[a-f0-9]{12}'


def numbered(sections, prefix):
    for section in sections:
        m = re.fullmatch(prefix + r'(\d+)', section['title'])
        if section['level'] == 2 and m:
            yield int(m[1]), section


def fields(section, level):
    found = C.split_sections(section['full'])
    return {name: [s['full'].strip() for s in found if s['level'] == level and s['title'] == name]
            for name in FIELDS}


def choices(text):
    return [re.fullmatch(r'\s*[-*]\s*([アイウ])[．.：:]\s*(.*)', line)
            for line in text.splitlines() if line.strip()]


def contains_form(word, text):
    if word in text:
        return True
    endings = {
        'む': 'ん[だで]|み(?:ます|ながら|、)|まない',
        'ぶ': 'ん[だで]|び(?:ます|ながら|、)|ばない',
        'ぬ': 'ん[だで]|に(?:ます|ながら|、)|なない',
        'く': 'い[たて]|き(?:ます|ながら|、)|かない',
        'ぐ': 'い[だで]|ぎ(?:ます|ながら|、)|がない',
        'す': 'し(?:[たて]|ます|ながら|、)|さない',
        'る': 'っ[たて]|り(?:ます|ながら|、)|らない|[たて]|ない',
        'つ': 'っ[たて]|ち(?:ます|ながら|、)|たない',
        'う': 'っ[たて]|い(?:ます|ながら|、)|わない',
    }
    ending = endings.get(word[-1:]) if word else None
    return bool(ending and len(word) > 2 and re.search(re.escape(word[:-1]) + '(?:' + ending + ')', text))


def outcome(findings):
    states = {x['判定'] for x in findings}
    return next((s for s in (C.NG, C.UNV, C.CHECK, C.OK, C.UNV_REVIEW, C.NA) if s in states), C.UNV)


def section_rows(sections, title, key):
    section = next((s for s in sections if s['title'] == title), None)
    if section is None:
        return {}
    rows = C.md_table(section['own'])
    indexed = {}
    for item in rows:
        idx = next((item[k] for k in ('行', '問') if k in item), '')
        if idx.isdecimal() and key in item:
            num = int(idx)
            if num in indexed:
                indexed[num] = None
            else:
                indexed[num] = item
    return indexed


def decision(value, single):
    m = re.fullmatch(r'(現案採用|採用|改善採用|統合採用|再作問|保留)\s*([XY])?', value or '')
    if not m:
        return '', ''
    return ('単独案' if single else (m[2] or ''), '現案採用' if m[1] == '採用' else m[1])


def check_ruby(add, text, field, target, category, grades):
    parsed, errors, warnings = C.parse_ruby(text)
    for message in errors:
        add('ふりがな', 'HTML・ruby構造', C.NG, message, text, 'ruby・rtのみ。属性なし、正しい対応、親文字と読み必須', '作問ルール 第2版', field)
    for message in warnings:
        add('ふりがな', '読みの文字種', C.CHECK, message, text, 'ひらがな・カタカナ等', '作問ルール 第2版', field)
    for char in sorted({c for part in parsed if part[0] == 'text' for c in part[1] if C.is_kanji(c)}):
        grade = grades.get(char, 0)
        if grade == 0 or grade >= 4:
            add('ふりがな', '配当漢字のルビ', C.NG, 'ルビなし', text, '小4以上・配当表外にはルビ必須',
                '作問ルール 第2版', field, char, f'小{grade}' if grade else '配当表外')
    if category == '四字熟語':
        plain, spans = C.ruby_spans(text)
        ranges = {(start, end) for start, end, _ in spans}
        for m in re.finditer(re.escape(target), plain):
            if m.span() not in ranges:
                add('ふりがな', '四字熟語全体のルビ', C.NG, '対象語句全体を覆うルビがありません', text,
                    '対象四字熟語全体にルビ', '作問ルール 第2版', field, target)


def check_problem(add, no, row, num, meta, parts, source, grades):
    for key, expected in [('教材No.', f'{no:03d}'), ('元データ行番号', str(row)), ('語句', source['word']),
                          ('読み', source['reading']), ('分類', source['category'])]:
        actual = C.ruby_plain(meta.get(key, ''))
        status = C.OK if actual == expected else C.NG
        if key == '語句' and expected == '口は災いの門（元）' and actual in ('口は災いの門', '口は災いの元'):
            status = C.CHECK
        add('元データ照合', key, status, '', actual, expected, '元TSV・D-23')
    add('問題構造', '問題番号と元データ行番号', C.OK if num == row else C.NG, '', str(num), str(row))
    body = {}
    for key, values in parts.items():
        group = '意味・解説' if key in FIELDS[3:] else '問題構造'
        good = len(values) == 1 and bool(values[0]) and not C.HEADING_RE.search(values[0])
        add(group, key + 'の独立項目', C.OK if good else C.NG,
            f'見出し{len(values)}件', '\n'.join(values), '各問内に独立した非空欄が1件')
        body[key] = values[0] if len(values) == 1 else ''
    fmt, word = meta.get('出題形式', ''), source['word']
    add('問題構造', '出題形式', C.OK if fmt in ('A', 'B') else C.NG, '', fmt, 'AまたはB')
    plain = C.ruby_plain(body['問題文'])
    expected_word = word
    if word == '口は災いの門（元）' and word not in plain:
        expected_word = next((w for w in ('口は災いの門', '口は災いの元') if w in plain), word)
        if expected_word != word:
            add('問題構造', '対象語句の別表記', C.CHECK, 'D-23の別表記', plain, word, 'D-23')
    add('問題構造', '問題文の対象語句', C.OK if expected_word in plain else C.NG, '', plain, expected_word)
    suffix = {'A': '意味として正しいものを選びなさい。', 'B': '使い方として正しいものを選びなさい。'}
    expected = f'「{expected_word}」の' + suffix.get(fmt, '')
    opposite = suffix.get('B' if fmt == 'A' else 'A')
    state = C.OK if plain == expected else (C.NG if not plain or plain.endswith(opposite) else C.CHECK)
    add('問題構造', '問題文と形式の対応', state, '', plain, expected)
    parsed = choices(body['選択肢'])
    options = [(m[1], m[2].strip()) for m in parsed if m]
    labels = [k for k, _ in options]
    good = len(parsed) == 3 and sorted(labels) == sorted('アイウ') and all(text for _, text in options)
    add('問題構造', '選択肢構造', C.OK if good else C.NG, '', body['選択肢'], 'ア・イ・ウ各1件、本文必須')
    option_texts = [C.ruby_plain(x) for _, x in options]
    add('問題構造', '選択肢の重複', C.OK if len(option_texts) == len(set(option_texts)) else C.NG,
        '', body['選択肢'], '親文字の本文が完全一致する選択肢なし')
    ans = body['正解']
    add('問題構造', '正解記号', C.OK if len(ans) == 1 and labels.count(ans) == 1 else C.NG, '', ans, '存在するア・イ・ウの1件')
    if fmt == 'B':
        for key, text in options:
            add('問題構造', 'B形式の選択肢に対象語句', C.OK if contains_form(word, C.ruby_plain(text)) else C.CHECK,
                f'選択肢{key}。語句または定型的な活用を特定できない場合は要確認', text, word)
    else:
        add('問題構造', 'B形式の選択肢に対象語句', C.NA)
    meaning, explanation = (C.ruby_plain(body[x]) for x in FIELDS[3:])
    if meaning and explanation:
        add('意味・解説', '意味と解説の同文', C.CHECK if meaning == explanation else C.OK, '', meaning, '別項目として内容を確認')
    if explanation:
        n = len(re.findall(r'[。！？!?]+', explanation)) + int(explanation[-1] not in SENT_END)
        add('意味・解説', '解説の文数', C.OK if 1 <= n <= 3 else C.CHECK, f'{n}文', explanation, '1〜3文', 'D-40')
        hit = re.findall(r'(?<![ァ-ヺー])[アイウ](?![ァ-ヺー])', explanation)
        add('意味・解説', '選択肢記号への依存', C.CHECK if hit else C.OK, '・'.join(hit), explanation, '選択肢記号に依存しない', 'D-40')
    learner = [(key, body[key]) for key in ('問題文', *FIELDS[3:])]
    learner += [(f'選択肢{key}', text) for key, text in options]
    for field, text in learner:
        if text:
            check_ruby(add, text, field, word, source['category'], grades)
    add('ふりがな', 'ルビ検査を実施', C.OK)
    for item in REVIEW_ONLY:
        add('国語レビュー', item, C.UNV_REVIEW)
    return body


def reference_set(gp, candidates):
    keys = set(re.findall(KEY_PATTERN, gp))
    named = [p for p in candidates if p.name in gp]
    matching = [(p, text) for p in (named or candidates) if
                (m := re.search(r'^- 検証キー：(' + KEY_PATTERN + r')\b', text := p.read_text(encoding='utf-8-sig'), re.M))
                and m[1] in keys]
    if len(matching) == 1:
        return matching[0]
    return None, ''


def comparison_drafts(text, single):
    result = {}
    for row, section in numbered(C.split_sections(text), '問題' if single else '比較'):
        if single:
            result[row, '単独案'] = section, 3
        else:
            for s in C.split_sections(section['full']):
                if s['level'] == 3 and s['title'] in ('問題案X', '問題案Y'):
                    result[row, s['title'][-1]] = s, 4
    return result


def compare_adoption(add, case, body, meta, gp, record, drafts, originals, instructions, single):
    if not gp:
        add('採用判断照合', 'GP採用判断行', C.UNV, 'GPの採用判断行を一意に取得できません')
        return {}
    origin, kind = decision(gp.get('GP判断'), single)
    case.update(採用元=origin, 採用区分=kind)
    for key, actual, expected in [('予定正解', body['正解'], gp.get('予定正解', '')), ('採用した出題形式', meta.get('出題形式', ''), gp.get('形式', ''))]:
        add('採用判断照合', key, C.OK if actual == expected and expected else (C.UNV if not expected else C.NG),
            '', actual, expected, 'GP採用判断資料')
    if record and origin and kind:
        actual = (record.get('採用元'), decision(record.get('④の採用区分'), single)[1], record.get('正解'))
        expected = (origin, kind, gp.get('予定正解'))
        add('採用判断照合', '制作管理欄の採用元・採用区分・正解', C.OK if actual == expected else C.NG,
            '', '／'.join(x or '' for x in actual), '／'.join(x or '' for x in expected), 'GP採用判断資料')
        add('採用判断照合', '制作管理欄の変更記録', C.OK if record.get('⑤の変更', '').strip() else C.CHECK,
            '', record.get('⑤の変更', ''), '変更箇所の記録')
    else:
        add('採用判断照合', '制作管理欄の採用元・修正履歴', C.UNV, '管理欄または採用判断を一意に読めません')
    draft = drafts.get((case['元データ行番号'], origin))
    diff = {'修正指示': instructions, '⑤の変更記録': record.get('⑤の変更', '') if record else '', '変更': {}}
    if not draft:
        add('採用判断照合', '採用元の原文照合', C.UNV, '検証キーと採用元に対応する資料を特定できません')
        diff['未照合'] = '検証キーと採用元に対応する比較・単独レビュー資料'
        return diff
    section, level = draft
    raw = fields(section, level)
    initial = originals.get((case['元データ行番号'], origin))
    if initial is None or any((raw[k] or [''])[0] != (initial.get(k) or '') for k in COMPARE_FIELDS):
        add('採用判断照合', '採用元資料と初回作問', C.UNV if initial is None else C.CHECK,
            '対応原稿を取得できません' if initial is None else '採用元資料と初回作問の本文に差があります')
    else:
        add('採用判断照合', '採用元資料と初回作問', C.OK)
    draft_format = C.kv_lines(section['own'])[0].get('出題形式', '')
    add('採用判断照合', '採用元の出題形式', C.OK if draft_format and draft_format == gp.get('形式') else (C.UNV if not draft_format else C.CHECK),
        '', draft_format, gp.get('形式', ''), 'GP採用判断資料')
    for key in COMPARE_FIELDS:
        if len(raw[key]) != 1:
            add('採用判断照合', '採用元の' + key, C.UNV, '採用元欄を一意に取得できません')
            continue
        before, after = raw[key][0], body[key]
        if before != after:
            diff['変更'][key] = {'前': before, '後': after}
        if kind == '現案採用' and key != '学習者向け解説':
            add('採用判断照合', '現案採用の維持・' + key,
                C.OK if C.ruby_plain(before) == C.ruby_plain(after) else C.CHECK,
                'ルビの差は許容。本文変更はGP確認', after, before, 'GP採用判断資料')
    if kind == '改善採用':
        quoted = re.findall(r'([アイウ])「([^」]+)」', instructions)
        option_by_label = {m[1]: C.ruby_plain(m[2]) for m in choices(body['選択肢']) if m}
        evidence = [f'{label}の文案：{"一致" if C.ruby_plain(proposal) == option_by_label.get(label) else "差あり"}'
                    for label, proposal in quoted]
        add('採用判断照合', '改善指示と実際の変更', C.CHECK,
            '。'.join([*evidence, '自然言語の修正指示と実際の変更は採用差分でGPが確認']),
            str(diff['変更']), instructions, 'GP採用判断資料')
    return diff


def validate(root, cfg, nos, instruction):
    review = root / '05_レビュー'
    manage = Path(cfg['output_dir'])
    source = C.load_source(cfg['anki_goku_dir'])
    grade_path = Path(cfg['kanji_table'])
    grades = C.load_kanji_table(grade_path)
    if not grades:
        raise ValueError('学年別漢字配当表を読み込めません')
    duplicate_path = manage / '重複語句管理表.csv'
    with duplicate_path.open(encoding='utf-8-sig', newline='') as stream:
        duplicate_rows = list(csv.DictReader(stream))
    map_path = manage / '匿名化対応表.csv'
    assignments = read_map(str(map_path))
    initial_files = {a['name']: C.find_problem_files(a['dir'])[0] for a in cfg['authors']}
    rules = list((root / '03_作問ルール').glob('*.md'))
    paths = {grade_path, duplicate_path, map_path, Path(cfg['_path']), instruction, *rules,
             root / '01_企画・設計/語句問題検証・匿名比較資料生成_技術設計.md',
             root / '01_企画・設計/決定事項・検討履歴.md'}
    paths.update(Path(x['path']) for x in source.values())
    all_results, problems, file_counts, diffs = [], [], {}, {}
    loaded = 0
    for no in nos:
        file = review / '05_修正版' / f'語句修正版_No{no:03d}.md'
        gp_path = review / '04_GP' / f'語句採用判断_No{no:03d}.md'
        single = no in (36, 37)
        paths.update((file, gp_path))
        for a in cfg['authors']:
            if no in initial_files[a['name']]:
                paths.add(Path(initial_files[a['name']][no]))
        raw = file.read_bytes() if file.exists() else b''
        try:
            text = raw.decode('utf-8-sig')
            readable = True
        except UnicodeDecodeError:
            readable, text = False, ''
        loaded += bool(text.strip())
        sections = C.split_sections(text.replace('\r\n', '\n').replace('\r', '\n'))
        parsed = list(numbered(sections, '問題'))
        cs = [C.kv_lines(s['own'])[0] for _, s in parsed]
        rows = [m.get('元データ行番号') for m in cs]
        nrs = [n for n, _ in parsed]
        gp_text = gp_path.read_text(encoding='utf-8-sig') if gp_path.exists() else ''
        gp_sections = C.split_sections(gp_text)
        decisions = section_rows(gp_sections, '採用判断一覧', 'GP判断')
        records = section_rows(sections, '採用元と修正履歴', '採用元')
        candidates = sorted(Path(cfg['compare_dir']).glob(f'語句*No{no:03d}*.md'))
        paths.update(candidates)
        ref, comparison = reference_set(gp_text, candidates)
        drafts = comparison_drafts(comparison, single)
        by_label = {}
        if ref and single:
            names = [a for a, files in initial_files.items() if no in files]
            if len(names) == 1:
                by_label['単独案'] = names[0]
        elif ref:
            mapped = [r for r in assignments if r['教材No.'] == f'{no:03d}' and r['比較資料ファイル名'] == ref.name
                      and r['検証キー'] in comparison]
            if len(mapped) == 1:
                by_label = {k: mapped[0][k] for k in 'XY'}
        originals = {}
        for label, author in by_label.items():
            path = initial_files.get(author, {}).get(no)
            if path:
                info = C.parse_problem_file(path, author)
                originals.update({(p['num'], label): p['fields'] for p in info['problems']})
        instructions = {}
        for s in gp_sections:
            m = re.match(r'(\d+)\. ', s['title'])
            if s['level'] == 3 and m:
                instructions[int(m[1])] = s['own'].strip()
        counts = Counter()
        formats = Counter()

        def record(group, item, result, detail='', original='', expected='', rule='本指示書',
                   field='', char='', grade='', *, row=None, word=''):
            all_results.append({'教材No.': f'{no:03d}', '元データ行番号': row, '語句': word, '該当ファイル': file.name,
                                '分類グループ': group, '該当項目': item, '判定': result, '指摘内容': detail,
                                '該当する原文': original, '期待される基準': expected, '参照ルール・決定事項': rule,
                                '欄': field, '該当漢字': char, '配当学年': grade})

        record('問題構造', 'ファイル・文字コード', C.OK if readable and text.strip() else C.NG,
               'UTF-8' if readable and text.strip() else '欠落・空ファイル・UTF-8形式不正')
        record('問題構造', 'BOM・改行コード', C.CHECK if raw.startswith(b'\xef\xbb\xbf') or b'\r' in raw else C.OK,
               f'BOM={raw.startswith(bytes.fromhex("efbbbf"))}、CRLF={raw.count(bytes.fromhex("0d0a"))}')
        titles = [s for s in sections if s['level'] == 1]
        expected_title = file.stem
        good_title = len(titles) == 1 and titles[0]['title'] == expected_title and C.kv_lines(titles[0]['own'])[0].get('教材No.') == f'{no:03d}'
        record('問題構造', 'ファイル名・教材No.', C.OK if good_title else C.NG, expected=expected_title)
        record('問題構造', '問題番号・元データ行番号の完全性',
               C.OK if sorted(nrs) == list(range(1, 7)) and sorted(x or '' for x in rows) == list('123456') else C.NG,
               original=f'問題番号={nrs}、行番号={rows}', expected='各1〜6が1件ずつ')
        record('採用判断照合', '比較・単独資料とGPの検証キー', C.OK if ref else C.UNV,
               ref.name if ref else '一致する資料を一意に特定できません', expected='GP判断と資料の検証キー一致')
        if ref and not single:
            version = re.search(r'^- 比較資料版：(第\d+版)', comparison, re.M)
            if version:
                other_versions = re.findall(r'(?:比較資料(?:版)?\s*[：:]?\s*)(第\d+版)', gp_text)
                if other_versions:
                    record('採用判断照合', '匿名比較資料の版', C.OK if set(other_versions) == {version[1]} else C.NG,
                           original='／'.join(other_versions), expected=version[1])
        source_rows = source.get(no, {}).get('rows', [])
        if len(source_rows) != 6:
            record('元データ照合', '正本TSVの行数', C.UNV, f'正本の行数 {len(source_rows)}', expected='6行')
        src_rows = {r['row']: r for r in source_rows}
        for row in range(1, 7):
            src = src_rows.get(row, {})
            word = src.get('word', '')
            start = len(all_results)
            def add(*args):
                record(*args, row=row, word=word)
            case = {'教材No.': f'{no:03d}', '元データ行番号': row, '語句': word, '分類': src.get('category', ''),
                    '出題形式': '', '採用元': '', '採用区分': '', '正解記号': '', '項目': {},
                    '検証対象を抽出': False}
            found = [(num, section, meta) for (num, section), meta in zip(parsed, cs) if meta.get('元データ行番号') == str(row)]
            if len(found) == 1 and src:
                num, section, meta = found[0]
                case['検証対象を抽出'] = True
                parts = fields(section, 3)
                case['意味・解説項目数'] = {k: sum(bool(v) for v in parts[k]) for k in FIELDS[3:]}
                body = check_problem(add, no, row, num, meta, parts, src, grades)
                case.update(出題形式=meta.get('出題形式', ''), 正解記号=body['正解'], 項目=body)
                formats[src['category'], case['出題形式']] += 1
                if body['正解'] in ('ア', 'イ', 'ウ'):
                    counts[body['正解']] += 1
                diffs[(no, row)] = compare_adoption(add, case, body, meta, decisions.get(row), records.get(row),
                                                    drafts, originals, instructions.get(row, ''), single)
            else:
                add('元データ照合', '対象問題と元TSVの対応', C.UNV, '問題または元TSV行を一意に抽出できません')
                for group in GROUPS[1:-1]:
                    add(group, '対象問題の検証', C.UNV, '問題または元TSV行を一意に抽出できません')
            if no not in DUPLICATES.get(word, {}):
                add('重複語句', '指定重複語句', C.NA)
            case['findings'] = all_results[start:]
            problems.append(case)
        expected = Counter({(cat, form): value for cat, fmts in STD_COMPOSITION.items() for form, value in fmts.items() if value})
        record('問題構造', '教材No.別の出題構成', C.OK if formats == expected else C.NG,
               original='、'.join(f'{cat}{fmt}={n}' for (cat, fmt), n in sorted(formats.items())), expected='分類別1/1、2/0、1/1。A4・B2')
        file_counts[f'{no:03d}'] = {k: counts[k] for k in 'アイウ'}
    duplicate_summary = []
    for word, settings in DUPLICATES.items():
        pair = [p for p in problems if p['語句'] == word and int(p['教材No.']) in settings]
        identical = len(pair) == 2 and all(
            C.ruby_plain(pair[0]['項目'].get(k, '')) == C.ruby_plain(pair[1]['項目'].get(k, '')) for k in ('問題文', '選択肢', '正解'))
        if len(pair) == 2:
            meanings = [C.ruby_plain(p['項目'].get('語句の意味', '')) for p in pair]
            if meanings[0] != meanings[1]:
                duplicate_summary.append(f'{word}の意味の表現差（GP確認）\n' +
                                         '\n'.join(f'- No.{p["教材No."]} {m}' for p, m in zip(pair, meanings)))
        for p in pair:
            number = int(p['教材No.'])
            matches = [r for r in duplicate_rows if r['掲載No.'] == p['教材No.'] and r['語句'] == word
                       and r['元データ行番号'] == str(p['元データ行番号'])]
            assigned = settings[number]
            table_format = matches[0].get('最終採用形式', '') if len(matches) == 1 else ''
            good = bool(p['検証対象を抽出'] and p['出題形式'] == assigned and len(matches) == 1
                        and (not table_format or table_format == assigned) and not identical)
            summary = f'No.{p["教材No."]} {word} {p["出題形式"]}（指定{assigned}）'
            duplicate_summary.append(f'{summary} {"OK" if good else "NG"}')
            finding = {'教材No.': p['教材No.'], '元データ行番号': p['元データ行番号'], '語句': word,
                       '該当ファイル': f'語句修正版_No{number:03d}.md', '分類グループ': '重複語句', '該当項目': '指定形式・収録・同一問題',
                       '判定': C.OK if good else C.NG, '指摘内容': summary, '該当する原文': p['項目'].get('問題文', ''),
                       '期待される基準': '指定形式・収録および同一問題の回避', '参照ルール・決定事項': 'D-25・本指示書',
                       '欄': '', '該当漢字': '', '配当学年': ''}
            if identical:
                finding['指摘内容'] += '。問題文・選択肢・正解が完全に同一'
            all_results.append(finding)
            p['findings'].append(finding)
    expected_duplicates = sum(no in nos for entries in DUPLICATES.values() for no in entries)
    actual_duplicates = sum(x['分類グループ'] == '重複語句' and x['判定'] != C.NA for x in all_results)
    global_findings = []
    def global_check(item, status, detail, expected):
        global_findings.append({'教材No.': '', '元データ行番号': None, '語句': '', '該当ファイル': '',
                                '分類グループ': '全体', '該当項目': item, '判定': status, '指摘内容': detail,
                                '該当する原文': detail, '期待される基準': expected, '参照ルール・決定事項': '本指示書',
                                '欄': '', '該当漢字': '', '配当学年': ''})
    global_check('指定重複語句の収録数', C.OK if actual_duplicates == expected_duplicates else C.NG,
                 str(actual_duplicates), str(expected_duplicates))
    format_counts = Counter(p['出題形式'] for p in problems)
    adoption_counts = Counter(p['採用区分'] for p in problems)
    global_check('全対象のA・B形式', C.OK if format_counts == {'A': 4*len(nos), 'B': 2*len(nos)} else C.NG,
                 str(dict(format_counts)), f'A {4*len(nos)}、B {2*len(nos)}')
    if nos == list(range(1, 38)):
        global_check('採用区分の総数', C.OK if adoption_counts == {'現案採用': 160, '改善採用': 62} else C.NG,
                     str(dict(adoption_counts)), '現案採用160・改善採用62、その他0')
        folder = review / '05_修正版'
        unexpected = sorted(p.name for p in folder.glob('語句修正版_No*.md')
                            if not re.fullmatch(r'語句修正版_No\d{3}\.md', p.name)
                            or (p.stem[-3:].isdigit() and int(p.stem[-3:]) not in nos and int(p.stem[-3:]) < 38))
        global_check('対象ファイルの件数・重複', C.OK if loaded == 37 and not unexpected else C.NG,
                     f'{loaded}ファイル。想定外: {unexpected}', '37ファイル、同一教材の別名ファイルなし')
    all_results.extend(global_findings)
    programs = {p.name: C.sha256_file(p) for p in (Path(__file__), *(Path(__file__).with_name(n) for n in
                ('goku_common.py', 'goku_validate.py', 'goku_compare.py')))}
    inputs = {str(p): C.sha256_file(p) if p.exists() else None for p in sorted(paths)}
    context = {'対象教材No.': nos, '入力SHA256': inputs, 'プログラムSHA256': programs,
               '指定重複語句': DUPLICATES, '適用資料版': ['作問ルール2', '作問指示テンプレート1', '比較・採用ルール2',
                   '比較・レビュー指示テンプレート2', '技術設計2', '⑥-1指示書']}
    hashed = {'対象教材No.': nos, '入力': sorted(inputs.items()), 'プログラム': programs}
    key = C.sha256_bytes(json.dumps(hashed, sort_keys=True, ensure_ascii=False).encode())[:12]
    return key, context, problems, all_results, diffs, loaded, format_counts, adoption_counts, file_counts, duplicate_summary


def write_csv(path, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def save(out, result):
    key, context, problems, findings, diffs, loaded, formats, adoptions, answer_by_file, dup = result
    dest = out / key
    if dest.exists():
        raise FileExistsError(f'同じ検証キーの既存結果があります：{key}')
    out.mkdir(parents=True, exist_ok=True)
    now = C.jst_now()
    stats = Counter(x['判定'] for x in findings)
    answer = Counter()
    for values in answer_by_file.values():
        answer.update(values)
    rows = []
    for p in problems:
        fs = p['findings']
        counts = Counter(x['判定'] for x in fs)
        row = {k: p[k] for k in ('教材No.', '元データ行番号', '語句', '分類', '出題形式', '採用元', '採用区分', '正解記号')}
        row.update({g+'結果': outcome([x for x in fs if x['分類グループ'] == g]) for g in GROUPS})
        row.update({'総合的な機械判定': outcome([x for x in fs if x['判定'] != C.UNV_REVIEW]),
                    'NG件数': counts[C.NG], '要確認件数': counts[C.CHECK], '未検証件数': counts[C.UNV],
                    '未検証（国語レビュー対象）件数': counts[C.UNV_REVIEW]})
        rows.append(row)
    issues = [{'指摘ID': f'R{i:04d}', **x} for i, x in enumerate(
        (x for x in findings if x['判定'] in (C.NG, C.CHECK, C.UNV)), 1)]
    summary = {'検証キー': key, '実行日時': now, 'ファイル数': loaded,
               '問題数': sum(p['検証対象を抽出'] for p in problems), 'A形式': formats['A'], 'B形式': formats['B'],
               **{k: sum(p.get('意味・解説項目数', {}).get(k, 0) == 1 for p in problems) for k in FIELDS[3:]},
               '判定': {k: stats[k] for k in C.RESULT_ORDER},
               **{label: sum(r[key] > 0 for r in rows) for key, label in [('NG件数', 'NGのある問題数'),
                   ('要確認件数', '要確認のある問題数'), ('未検証件数', '機械的検証未実施のある問題数')]},
               '採用判断との明確な不一致件数': sum(x['判定'] == C.NG and x['分類グループ'] == '採用判断照合' for x in findings),
               '正解位置': dict(answer), '採用区分': dict(adoptions)}
    report = ['# 修正版再検証レポート', '', f'- 実行日時 {now}', f'- 検証キー `{key}`',
              '- 対象 ' + '、'.join(f'No.{n:03d}' for n in context['対象教材No.']),
              '- 適用資料 ' + '、'.join(context['適用資料版']),
              '- 参照資料 正本TSV・初回作問・匿名比較または単独レビュー・GP採用判断・学年別漢字配当表・重複語句管理表',
              '- 使用プログラム ' + '、'.join(context['プログラムSHA256']),
              '- 項目判定数と該当問題数は別集計。国語レビュー対象の未検証は機械検証未実施と区別。',
              '- 採用差分の要確認は、自然言語の改稿指示や現案からの文面変更の確認を含む。', '',
              '## 全体集計', '', '| 項目 | 結果 |', '|---|---|']
    report += [f'| {k} | {v} |' for k, v in summary.items() if k not in ('検証キー', '実行日時', '判定')]
    report += [f'| 項目判定 {k} | {stats[k]} |' for k in C.RESULT_ORDER]
    report += ['', '## 検証項目別', '', '| 分類 | 項目 | ' + ' | '.join(C.RESULT_ORDER) + ' |',
               '|---|---|' + '---:|' * len(C.RESULT_ORDER)]
    item_counts = {}
    for x in findings:
        item_counts.setdefault((x['分類グループ'], x['該当項目']), Counter())[x['判定']] += 1
    report += ['| ' + ' | '.join([*item, *(str(counter[s]) for s in C.RESULT_ORDER)]) + ' |'
               for item, counter in sorted(item_counts.items())]
    report += ['', '## 正解位置', '', '| 教材No. | ア | イ | ウ |', '|---|---:|---:|---:|']
    report.extend(f'| {n} | {ct["ア"]} | {ct["イ"]} | {ct["ウ"]} |' for n, ct in answer_by_file.items())
    report += [f'| 合計 | {answer["ア"]} | {answer["イ"]} | {answer["ウ"]} |', '', '## 重複語句', '', *dup,
               '', '## 採用判断との照合・指摘の参照先', '',
               '- 採用判断の区分・出題形式・予定正解・制作管理欄を照合。元案からの変更と改稿指示は「採用差分」を参照。',
               '- NG・要確認・機械的検証未実施の原文・基準は「指摘一覧」を参照。', '',
               '## 指摘の概要', '', '| 判定 | 主な項目 | 件数 |', '|---|---|---:|']
    issue_counts = Counter((x['判定'], x['該当項目']) for x in issues)
    for (status, item), count in sorted(issue_counts.items()):
        report.append(f'| {status} | {item} | {count} |')
    changelog = ['# 修正版再検証 採用差分', '', f'- 検証キー `{key}`', '']
    for p in problems:
        ident = int(p['教材No.']), p['元データ行番号']
        d = diffs.get(ident, {})
        delta = d.get('変更', {})
        changelog += [f'## No.{p["教材No."]} 行{ident[1]} {p["語句"]}', '',
                      f'- 採用 {p["採用元"]}／{p["採用区分"]}',
                      f'- ⑤の管理欄 {d.get("⑤の変更記録") or "取得できず"}']
        if d.get('未照合') or not d:
            changelog += [f'- 未照合 {d.get("未照合", "採用判断行または対象問題")}', '']
        elif not delta and p['採用区分'] == '現案採用':
            changelog += ['- 採用元の問題文・選択肢・正解・解説との差分なし', '']
        else:
            changelog += ['', '### ④の修正指示・再検証事項', '', d.get('修正指示') or '抽出できず', '']
            for field, values in delta.items():
                changelog += [f'### {field}', '']
                for label, value in values.items():
                    changelog += [f'**{label}**', '', value, '']
    payload = {'集計': summary, '検証条件': context, '全問': rows, '全判定': findings, '指摘事項': issues,
               '正解位置（教材別）': answer_by_file, '重複語句': dup,
               '採用差分': {f'{no:03d}-{row}': d for (no, row), d in diffs.items()}}
    with tempfile.TemporaryDirectory(prefix='.revalidate-', dir=out) as temp:
        folder = Path(temp) / key
        folder.mkdir()
        write_csv(folder / '修正版再検証_全問結果.csv', rows)
        if issues:
            write_csv(folder / '修正版再検証_指摘一覧.csv', issues)
        else:
            header = ['指摘ID', *findings[0]]
            (folder / '修正版再検証_指摘一覧.csv').write_text(','.join(header)+'\n', encoding='utf-8-sig')
        (folder / '修正版再検証レポート.md').write_text('\n'.join(report)+'\n', encoding='utf-8')
        (folder / '修正版再検証_採用差分.md').write_text('\n'.join(changelog)+'\n', encoding='utf-8')
        (folder / '修正版再検証_結果.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        (folder / '検証履歴.csv').write_text(f'実行日時,検証キー,対象ファイル数,対象問題数\n{now},{key},{loaded},{summary["問題数"]}\n', encoding='utf-8-sig')
        folder.rename(dest)
    print(json.dumps(summary, ensure_ascii=False))
    print(dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--instruction', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--nos', default='1-37')
    args = parser.parse_args()
    nos = C.parse_nos(args.nos)
    if not nos or not set(nos) <= set(range(1, 38)):
        parser.error('--nos は1〜37')
    if not args.instruction.is_file():
        parser.error('指示書を指定してください')
    config = C.load_config(args.root / '05_レビュー/01_機械的検証/goku_config.json')
    save(args.out, validate(args.root, config, nos, args.instruction))


if __name__ == '__main__':
    main()
