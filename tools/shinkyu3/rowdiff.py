"""バックアップ（修正前）と現在の元データを行単位で比較する。usage: rowdiff.py <Anki用データ> <backup dir> <out.json>"""
import sys, os, csv, io, json, hashlib, unicodedata
A, B, OUT = sys.argv[1:]
def fmt(b):
    return dict(bom=b[:3] == b'\xef\xbb\xbf', crlf=b.count(b'\r\n'), lf=b.count(b'\n') - b.count(b'\r\n'), endnl=b.endswith(b'\n'))
def rows(b):
    return list(csv.reader(io.StringIO(b.decode('utf-8-sig')), delimiter='\t'))
cur = {}
for cat in ('漢字', '語句'):
    for f in os.listdir(os.path.join(A, cat)):
        if f.endswith('.tsv'): cur[unicodedata.normalize('NFC', cat + '/' + f)] = os.path.join(A, cat, f)
res = []
for cat in ('漢字', '語句'):
    for f in sorted(os.listdir(os.path.join(B, cat))):
        rel = unicodedata.normalize('NFC', cat + '/' + f)
        b0 = open(os.path.join(B, cat, f), 'rb').read(); b1 = open(cur[rel], 'rb').read()
        if b0 == b1: continue
        f0, f1 = fmt(b0), fmt(b1); r0, r1 = rows(b0), rows(b1)
        ch = [dict(row=i + 1, col=c + 1, before=r0[i][c], after=r1[i][c]) for i in range(max(len(r0), len(r1)))
              for c in range(3) if i >= len(r0) or i >= len(r1) or r0[i][c] != r1[i][c]]
        res.append(dict(file=rel, sha_before=hashlib.sha256(b0).hexdigest(), sha_after=hashlib.sha256(b1).hexdigest(),
                        format_same=f0 == f1, fmt_before=f0, fmt_after=f1, rows_before=len(r0), rows_after=len(r1),
                        cols_after=sorted({len(r) for r in r1}), changes=ch))
json.dump(res, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
for x in res:
    print(x['file'], 'format_same' if x['format_same'] else ('FORMAT CHANGED', x['fmt_before'], x['fmt_after']), x['rows_before'], '->', x['rows_after'], 'cols', x['cols_after'], 'changes', [(c['row'], c['col']) for c in x['changes']])
print(len(res), 'files changed;', sum(len(x['changes']) for x in res), 'cells changed')
