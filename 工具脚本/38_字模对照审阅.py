# -*- coding: utf-8 -*-
"""38_字模对照审阅.py —— 双向验证工具：把文本与其真实字模并排渲染。

用途：翻译时若某句读不通，用本工具看该句每个字的**真实字形**，
判断是"字符认错"还是"原文如此"。字模直接读字库，不经过码表，是独立证据。

用法:
  python 38_字模对照审阅.py STAGE00 0x26035 0x26080
  python 38_字模对照审阅.py LABO 0xe800 0xea00
  python 38_字模对照审阅.py --codes d9 da dd df   # 只出单字放大图
"""
import os, sys, importlib.util as u
from PIL import Image, ImageDraw, ImageFont

HERE = '03_洛克人8/_dbg/mm8'
_s = u.spec_from_file_location('fl', os.path.join(HERE, 'fontlib.py'))
fl = u.module_from_spec(_s); _s.loader.exec_module(fl)
_s2 = u.spec_from_file_location('do', os.path.join(HERE, 'decode_orig.py'))
do = u.module_from_spec(_s2); _s2.loader.exec_module(do)
_s3 = u.spec_from_file_location('sc', '99_公共/工具/35_文本区全盘扫描.py')
sc = u.module_from_spec(_s3); _s3.loader.exec_module(sc)

T = do.load_table()
BASE = 0x2b000
Z = 14                     # 每纹素放大
try:
    F_LAB = ImageFont.truetype('C:/Windows/Fonts/consola.ttf', 15)
    F_TXT = ImageFont.truetype('C:/Windows/Fonts/msgothic.ttc', 15)
except Exception:
    F_LAB = F_TXT = ImageFont.load_default()


def glyph_img(buf, code):
    """从 COMNCHAR.PAC 字库渲染单个字形（16x16）"""
    band, cell = code // 16, code % 16
    base = BASE + band * 0x800 + cell * 8
    img = Image.new('L', (16, 16), 0)
    p = img.load()
    for r in range(16):
        row = buf[base + r * 128: base + r * 128 + 8]
        if len(row) < 8:
            continue
        for x in range(16):
            b = row[x // 2]
            nib = (b >> 4) & 0xf if x % 2 == 0 else b & 0xf
            p[x, r] = 0 if nib == 0 else 120 + nib * 19
    return img.resize((16 * Z, 16 * Z), Image.NEAREST)


_FONT_BUF = None


def font_buf():
    global _FONT_BUF
    if _FONT_BUF is None:
        files = {n: (lba, sz) for n, lba, sz in sc.list_files()}
        lba, sz = files['STDATA/COMNCHAR.PAC']
        _FONT_BUF = sc.read_at(sc.BIN, lba, sz)
    return _FONT_BUF


def get_buf(pac_name):
    files = {n: (lba, sz) for n, lba, sz in sc.list_files()}
    key = [n for n in files if pac_name.upper() in n.upper() and n.upper().endswith('.PAC')]
    if not key:
        raise SystemExit('找不到 %s' % pac_name)
    lba, sz = files[key[0]]
    return sc.read_at(sc.BIN, lba, sz), key[0]


def render_range(pac, start, end, out_png):
    buf, real = get_buf(pac)
    end = min(end, len(buf))
    # 按 fc 切句
    segs, a = [], start
    for i in range(start, end):
        if buf[i] == 0xfc:
            if i > a:
                segs.append((a, buf[a:i]))
            a = i + 1
    if end > a:
        segs.append((a, buf[a:end]))

    # 过滤：只保留像台词的句子
    from collections import Counter
    keep = []
    for off, seg in segs:
        body = [b for b in seg if b != 0xff and b != 0xfe]
        if len(body) < 2:
            continue
        if set(body) <= {0x00}:
            continue
        if len(body) >= 6:
            g = Counter(bytes(body)[i:i+3] for i in range(len(body)-2))
            if g.most_common(1)[0][1] / (len(body)-2) > 0.34:
                continue
        keep.append((off, seg))
    if not keep:
        print('该范围无可读句段'); return

    maxlen = max(len(s) for _, s in keep)
    CELL = 16 * Z + 6
    W = 80 + maxlen * CELL + 20
    H = 34 + len(keep) * (16 * Z + 52)
    img = Image.new('L', (max(W, 900), H), 14)
    dr = ImageDraw.Draw(img)
    dr.text((10, 8), '%s  %#x-%#x   (glyph = truth, mapping below)' % (real, start, end),
            fill=235, font=F_LAB)
    y = 34
    for off, seg in keep:
        dr.text((6, y + 16 * Z // 2), '%05x' % off, fill=140, font=F_LAB)
        txt = ''.join(T.get(b, '?') for b in seg if b < 0xe0 and b not in (0xfe,))
        for i, b in enumerate(seg):
            x = 80 + i * CELL
            if b >= 0xe0 or b == 0xfe:
                dr.text((x + 4, y + 16 * Z // 2), '<%02x>' % b, fill=90, font=F_LAB)
                continue
            img.paste(glyph_img(font_buf(), b), (x, y))
            dr.rectangle([x - 1, y - 1, x + 16 * Z, y + 16 * Z], outline=55)
            dr.text((x + 1, y + 16 * Z + 2), '%02x' % b, fill=255, font=F_LAB)
            dr.text((x + 1, y + 16 * Z + 18), T.get(b, '?'), fill=170, font=F_TXT)
        dr.text((80, y + 16 * Z + 34), '→ ' + txt, fill=210, font=F_TXT)
        y += 16 * Z + 52
    img.save(out_png)
    print('saved', out_png, '(%d 句)' % len(keep))


def render_codes(codes, out_png):
    CELL = 16 * Z + 10
    W = 20 + len(codes) * CELL
    H = 60
    img = Image.new('L', (W, H), 14)
    dr = ImageDraw.Draw(img)
    buf, _ = get_buf('COMNCHAR')
    for i, c in enumerate(codes):
        x = 10 + i * CELL
        img.paste(glyph_img(font_buf(), c), (x, 6))
        dr.text((x + 2, 6 + 16 * Z + 2), '%02X' % c, fill=255, font=F_LAB)
        dr.text((x + 2, 6 + 16 * Z + 20), T.get(c, '?'), fill=180, font=F_TXT)
    img.save(out_png)
    print('saved', out_png)


if __name__ == '__main__':
    args = sys.argv[1:]
    if not args:
        print(__doc__); raise SystemExit
    if args[0] == '--codes':
        codes = [int(a, 16) for a in args[1:]]
        render_codes(codes, os.path.join(HERE, '_check_codes.png'))
    else:
        pac = args[0]
        start = int(args[1], 0)
        end = int(args[2], 0) if len(args) > 2 else start + 0x200
        out = os.path.join(HERE, '_check_%s_%05x.png' % (pac.split('.')[0], start))
        render_range(pac, start, end, out)
