# usage: python3 -I sheet.py out.png in1.png in2.png ...  -> 4列のコンタクトシート
import sys
from PIL import Image
out, fs = sys.argv[1], sys.argv[2:]
ims = [Image.open(f).convert('RGB') for f in fs]
w, h = ims[0].size; cols = 4; rows = (len(ims) + cols - 1) // cols
sh = Image.new('RGB', (w * cols, h * rows), 'white')
for i, im in enumerate(ims): sh.paste(im.resize((w, h)), ((i % cols) * w, (i // cols) * h))
sh.thumbnail((2400, 2400)); sh.save(out); print(sh.size)
