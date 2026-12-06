# -*- coding: utf-8 -*-
"""43_VRAM字形核验.py — 从 savestate VRAM 按 PSX 4bpp 正确解码字库页字形,
与文件字模并排对比, 判断实机断笔是写入问题还是显示端问题"""
import struct, sys, os, json
import zstandard as zstd

SAV = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/人工数据/3.sav'
DBG = '03_洛克人8/_dbg'
NEW = '03_洛克人8/成品_试验0v5/Rockman 8 (CN) (Track 1).bin'

# ---- savestate → VRAM ----
d = open(SAV, 'rb').read()
pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
dctx = zstd.ZstdDecompressor()
rest = d[pos:]
obj = dctx.decompressobj()
obj.decompress(rest[:8 * 1024 * 1024])
rest = obj.unused_data
obj2 = dctx.decompressobj()
blob = obj2.decompress(rest[:32 * 1024 * 1024])
VRAM_OFF = 0x28215b
vram = blob[VRAM_OFF:VRAM_OFF + 0x100000]

def vram_read(cx, cy):
    return struct.unpack_from('<H', vram, (cy * 1024 + cx) * 2)[0]

def vram_glyph_4bpp(cx0, cy0):
    """从 VRAM (cx0,cy0) 起, 16x16 像素 4bpp (每u16=4像素, 低nib=左) → 16x16 nib 矩阵"""
    mat = []
    for r in range(16):
        row = []
        for k in range(4):
            v = vram_read(cx0 + k, cy0 + r)
            row += [v & 0xF, (v >> 4) & 0xF, (v >> 8) & 0xF, (v >> 12) & 0xF]
        mat.append(row)
    return mat

# ---- 文件侧 ----
import importlib.util as u
s1 = u.spec_from_file_location('sc', '99_公共/工具/35_文本区全盘扫描.py')
sc = u.module_from_spec(s1); s1.loader.exec_module(sc)
files = {n: (lba, sz) for n, lba, sz in sc.list_files()}
SEC, USER = 2352, 24
lba, sz = files['STDATA/COMNCHAR.PAC']
f = open(NEW, 'rb'); buf = bytearray()
for i in range((sz + 2047) // 2048):
    f.seek((lba + i) * SEC + USER); buf += f.read(2048)
f.close()
font_new = bytes(buf[:sz])

def file_glyph(code, fbase=0x2b000):
    band, cell = code // 16, code % 16
    base = fbase + band * 0x800 + cell * 8
    mat = []
    for r in range(16):
        row = []
        for x in range(16):
            b = font_new[base + r * 128 + x // 2]
            row.append((b & 0xF) if x % 2 == 0 else (b >> 4))  # 低nib=左
        mat.append(row)
    return mat

with open('03_洛克人8/_dbg/mm8/hack_chartable.json', encoding='utf-8') as fh:
    j = json.load(fh)
ch2cell = {v: int(k, 16) for k, v in j['cell2ch'].items()}

# ---- 找 VRAM 里字库页基址: 用"螺"格71 行8签名定位 ----
def find_font_base():
    code = ch2cell.get('螺')
    if code is None:
        code = 0x71
    band, cell = code // 16, code % 16
    base = 0x2b000 + band * 0x800 + cell * 8
    sig = font_new[base + 8 * 128: base + 8 * 128 + 8]
    s16 = struct.unpack('<4H', sig)
    if not any(s16):
        raise SystemExit('签名行全零, 换字')
    hits = []
    for y in range(512):
        for x in range(1020):
            if tuple(vram_read(x + k, y) for k in range(4)) == s16:
                hits.append((x, y))
    return hits, (cell, band)

hits, cb = find_font_base()
print('螺(格%02x) 行8 VRAM 命中: %s (期望 x=cell*4, y=0x20+band*16+8)' % (cb[1], hits[:6]))

# ---- 逐格全量对比: VRAM 字库页 vs 文件 ----
BASE_X, BASE_Y = 0, 0x20
diff_cells = []
match_rows = tot_rows = 0
for code in range(0x01, 0xE0):
    band, cell = code // 16, code % 16
    gv = vram_glyph_4bpp(BASE_X + cell * 4, BASE_Y + band * 16)
    gf = file_glyph(code)
    bad = 0
    for r in range(16):
        tot_rows += 1
        if gv[r] == gf[r]:
            match_rows += 1
        else:
            bad += 1
    if bad:
        diff_cells.append((code, bad))
print('VRAM vs 文件: 行匹配 %d/%d, 有差异格数 %d' % (match_rows, tot_rows, len(diff_cells)))
if diff_cells[:10]:
    print('差异格(前10):', ['%02x(%d行)' % c for c in diff_cells[:10]])

# ---- 并排大图: 实机问题字 听得到吗洛克人 + v5文件 ----
from PIL import Image, ImageDraw
PX = 12
SHOW = ['听', '得', '到', '吗', '洛', '克', '器', '能']
rows_n = len(SHOW)
img = Image.new('RGB', (4 * (16 * PX + 16) + 220, rows_n * (16 * PX + 8) + 20), (250, 250, 250))
dr = ImageDraw.Draw(img)
labels = ['v5文件', 'VRAM实机', '差集(红)', '文件放大2x']
for ri, ch in enumerate(SHOW):
    code = ch2cell.get(ch)
    if code is None:
        continue
    band, cell = code // 16, code % 16
    gf = file_glyph(code)
    gv = vram_glyph_4bpp(BASE_X + cell * 4, BASE_Y + band * 16)
    y0 = 10 + ri * (16 * PX + 8)
    dr.text((2, y0 + 60), '%s(%02x)' % (ch, code), fill=(0, 0, 0))
    for mode in range(3):
        x0 = 70 + mode * (16 * PX + 16)
        mat = gf if mode == 0 else (gv if mode == 1 else None)
        for r in range(16):
            for c in range(16):
                if mode == 2:
                    a, b = gf[r][c], gv[r][c]
                    color = (0, 0, 0) if a else ((255, 0, 0) if b else (235, 235, 235))
                else:
                    nib = mat[r][c]
                    color = (0, 0, 0) if nib == 7 else ((140, 140, 140) if nib == 6 else (235, 235, 235))
                dr.rectangle([x0 + c * PX, y0 + r * PX, x0 + c * PX + PX - 1, y0 + r * PX + PX - 1], fill=color)
for mi, lb in enumerate(labels):
    dr.text((70 + mi * (16 * PX + 16) + 40, 0), lb, fill=(0, 0, 120))
out = os.path.join(DBG, 'VRAM字形核验_v5.png')
img.save(out)
print('saved:', out)
