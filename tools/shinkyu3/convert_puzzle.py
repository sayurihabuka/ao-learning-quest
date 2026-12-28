"""Build the puzzle question bundle from the eight approved Markdown files."""

import argparse
import hashlib
import json
import re
from pathlib import Path

from goku_common import parse_ruby, ruby_plain


TYPES = (
    ('idiom', '慣用句', 10), ('four', '四字熟語', 10), ('radical', '部首', 8),
    ('two', '二字熟語', 5), ('three', '三字熟語', 5),
)
IDIOM_EXCEPTIONS = {
    'KWP-03-10': 'こ', 'KWP-04-03': 'は', 'KWP-04-04': 'なみだ',
    'KWP-05-01': 'め', 'KWP-06-02': 'なみだ',
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def questions_in(section):
    matches = re.findall(r'^### 問題(\d{2})([^\n]*)\n([\s\S]*?)(?=^### |\Z)', section, re.M)
    require([number for number, _, _ in matches] == [f'{i:02}' for i in range(1, 39)], '問題番号が不正です')
    return [(title, re.split(r'\n\n+', body.strip().removesuffix('---').strip())) for _, title, body in matches]


def table_rows(block):
    rows = [[cell.strip() for cell in line[1:-1].split('|')] for line in block.splitlines()]
    require(all(line.startswith('|') and line.endswith('|') for line in block.splitlines()), '表の区切りが不正です')
    require(len(rows) >= 3 and all(len(row) == len(rows[0]) for row in rows), '表の列数が不正です')
    require(all(re.fullmatch(r':?-+:?', cell) for cell in rows[1]), '表の見出し区切りが不正です')
    return [rows[0], *rows[2:]]


def parse_answer(blocks, kind):
    line = ruby_plain(blocks[0])
    require(line.startswith('**正解：') and line.endswith('**'), '正解欄が不正です')
    entry = line.removeprefix('**正解：').removesuffix('**')
    if kind in ('idiom', 'four'):
        answer = entry.removesuffix('（左から）').split('・')
    elif kind == 'radical':
        part, separator, _ = entry.partition('（')
        require(separator and len(part) == 1, '部首の正解が不正です')
        answer = [part, part]
    else:
        answer = [entry]
    require(all(len(character) == 1 for character in answer), '空欄の正解が一字ではありません')
    return answer, [table_rows(block) if block.startswith('|') else block for block in blocks]


def parse_question(id_, kind, category, question, answer_blocks):
    answer, explanation = parse_answer(answer_blocks, kind)
    data = dict(id=id_, kind=kind, category=category, instruction=question[0], answer=answer, explanation=explanation)
    if kind in ('idiom', 'four'):
        require(len(question) == 3 and re.fullmatch(r'\*\*.+\*\*', question[1]), '穴埋めの表記が不正です')
        blank = '○' if kind == 'idiom' else '□'
        prompt = question[1][2:-2]
        expected = IDIOM_EXCEPTIONS.get(id_)
        require(prompt.count(blank) == len(answer) == (len(expected) if expected else 2), '空欄数が一致しません')
        require(expected is None or ''.join(answer) == expected, '承認済み例外の正解と一致しません')
        data.update(prompt=prompt.split(blank), meaning=question[2])
    elif kind == 'radical':
        require(len(question) == 2, '部首問題の構成が不正です')
        headings, parts = table_rows(question[1])
        require(headings == ['一つ目', '二つ目'], '部首問題の見出しが不正です')
        require(all(len(part) == 2 and part.startswith('□') for part in parts), '部首の配置が不正です')
        data['parts'] = [part[1:] for part in parts]
    else:
        require(len(question) == 2 and len(answer) == 1, '熟語パズルの構成が不正です')
        heading, *rows = table_rows(question[1])
        if kind == 'two':
            figure = [rows[0][2], rows[2][0], rows[2][4], rows[4][2]]
            expected_rows = [['', '', figure[0], '', ''], ['', '', '↓', '', ''],
                             [figure[1], '→', '**□**', '→', figure[2]], ['', '', '↓', '', ''],
                             ['', '', figure[3], '', '']]
        else:
            figure = [rows[0][1], rows[1][0], rows[1][2], rows[2][1]]
            expected_rows = [['', figure[0], ''], [figure[1], '**□**', figure[2]], ['', figure[3], '']]
        require(not any(heading) and rows == expected_rows and all(len(part) == 1 for part in figure), '熟語の配置が不正です')
        data['figure'] = figure
    for text in [category, *question, *answer_blocks]:
        require(not parse_ruby(text)[1], 'rubyタグの構造が不正です')
    return data


def convert_round(path, number, digest):
    source = path.read_bytes()
    require(hashlib.sha256(source).hexdigest() == digest, f'{path.name} の指紋が採用記録と異なります')
    sections = re.split(r'(?m)^## ', source.decode('utf-8-sig'))
    require(len(sections) == 4 and all(sections[i].startswith(f'第{i}部｜') for i in range(1, 4)), '章構成が不正です')
    question_blocks = questions_in(sections[1])
    answer_blocks = questions_in(sections[2])
    formats = [(kind, name) for kind, name, count in TYPES for _ in range(count)]
    questions = []
    for i, ((kind, name), (title, question), (answer_title, answer)) in enumerate(
        zip(formats, question_blocks, answer_blocks), 1,
    ):
        id_ = f'KWP-{number:02}-{i:02}'
        try:
            require(title.startswith('｜') and ruby_plain(title[1:]) == name and not answer_title, '問題の見出しが不正です')
            questions.append(parse_question(id_, kind, title[1:], question, answer))
        except (ValueError, IndexError) as error:
            raise ValueError(f'{id_}: {error}') from error
    return dict(number=number, questions=questions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('approved_dir', type=Path)
    parser.add_argument('approval_record', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    approval = args.approval_record.read_text(encoding='utf-8-sig')
    fingerprints = re.findall(r'^\| ([1-8]) \| .*\| ([a-f0-9]{64}) \|$', approval, re.M)
    require([i for i, _ in fingerprints] == list('12345678'), '採用記録に全8回分の指紋がありません')
    rounds = []
    for i, digest in fingerprints:
        number = int(i)
        path = args.approved_dir / f'ことば・漢字パズル_第{number:02}回_問題・解答解説.md'
        rounds.append(convert_round(path, number, digest))
    text = '// 承認済みの確定問題データ 全8回・304問\nwindow.grade3PuzzleRounds = [\n'
    text += ',\n'.join(
        f'  {{"number": {item["number"]}, "questions": [\n'
        + ',\n'.join('    ' + json.dumps(q, ensure_ascii=False) for q in item['questions'])
        + '\n  ]}'
        for item in rounds
    )
    args.output.write_text(text + '\n];\n', encoding='utf-8')


if __name__ == '__main__':
    main()
