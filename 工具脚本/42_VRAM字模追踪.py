# -*- coding: utf-8 -*-
"""42_VRAM字模追踪.py — 从 DuckStation savestate 提取 VRAM，追踪对话框字模的真实来源
用法: python 42_VRAM字模追踪.py <savestate路径>
产出:
  - _dbg/vram_运行时.png            (字库页可视化)
  - 逐项对比: 字库页 vs COMNCHAR文件 / 半宽小字库 / 全VRAM签名搜索 / CLUT 扫描
"""
import struct, sys, os
import zstandard as zstd
import importlib.util as u

SAV = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/人工数据/SLPS-00630_2.sav'
DBG = '03_洛克人8/_dbg'

d = open(SAV, 'rb').read()
assert d[:4] == b'DUCC', 'magic错: %r' % d[:4]
pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
dctx = zstd.ZstdDecompressor()
vram = ram = None
# DuckStation: chunk0=GPU状态(0x24400), chunk1=合并内存blob (RAM+VRAM), VRAM @blob+0x28215b
rest = d[pos:]
obj = dctx.decompressobj()
raw0 = obj.decompress(rest[:8 * 1024 * 1024])
rest = obj.unused_data
obj = dctx.decompressobj()
blob = obj.decompress(rest[:32 * 1024 * 1024])
VRAM_OFF = 0x28215b
if len(blob) < VRAM_OFF + 0x100000:
    raise SystemExit('blob 太短: %#x' % len(blob))
vram = blob[VRAM_OFF:VRAM_OFF + 0x100000]
ram = blob[:0x200000]
print('VRAM 提取 OK (%dKB), RAM: %s' % (len(vram)//1024, '有' if ram else '无'))

# ---- 文件侧字库 ----
s1 = u.spec_from_file_location('sc', '99_公共/工具/35_文本区全盘扫描.py')
sc = u.module_from_spec(s1); s1.loader.exec_module(sc)
files = {n: (lba, sz) for n, lba, sz in sc.list_files()}
SEC, USER = 2352, 24
def load(path, name):
    lba, sz = files[name]
    f = open(path, 'rb'); out = bytearray()
    for i in range((sz + 2047) // 2048):
        f.seek((lba + i) * SEC + USER); out += f.read(2048)
    f.close(); return bytes(out[:sz])
ORIG = '03_洛克人8/原版/Rockman 8 - Metal Heroes (Japan) (Track 1).bin'
NEW = os.environ.get('MM8_BIN', '03_洛克人8/成品_试验0v5/Rockman 8 (CN) (Track 1).bin')
font_new = load(NEW, 'STDATA/COMNCHAR.PAC')
font_orig = load(ORIG, 'STDATA/COMNCHAR.PAC')

# VRAM 是 16bit/像素(5bit色深) 或按字节序; DuckStation VRAM blob = u16 LE 数组 1024x512
# 字库在文件里是 4bpp: 每 u16 像素含 4 个 nibble? PSX 4bpp SPRT: 每 16bit = 4 像素
# 文件 4bpp 行 = 8B/16px; 对应 VRAM 16bit x4
def file_row_bytes(fbase, code):
    band, cell = code // 16, code % 16
    base = fbase + band * 0x800 + cell * 8
    return [bytes(font_new[base + r * 128: base + r * 128 + 8]) for r in range(16)]

def vram_read(cx, cy):
    """读 VRAM (x,y) 的 u16"""
    return struct.unpack_from('<H', vram, (cy * 1024 + cx) * 2)[0]

def u16_to_4bpp(v):
    """PSX 4bpp: 一个 u16 = 4 像素, 每像素4bit, 低位在前"""
    return [v & 0xF, (v >> 4) & 0xF, (v >> 8) & 0xF, (v >> 12) & 0xF]

# 假设 A: 字库页在 (0,0x20), 直接映射: 文件 8B/行 = 4 个 u16
def check_hypothesis_A(fbase_font_vram_x=0, fbase_font_vram_y=0x20):
    ok = tot = 0
    for code in range(0x00, 0xE0):
        band, cell = code // 16, code % 16
        base = 0x2b000 + band * 0x800 + cell * 8
        for r in range(16):
            want = font_new[base + r * 128: base + r * 128 + 8]
            got = b''
            for k in range(4):
                v = vram_read(fbase_font_vram_x + cell * 4 + k,
                              fbase_font_vram_y + band * 16 + r)
                got += bytes(u16_to_4bpp(v))
            tot += 1
            if got == want:
                ok += 1
    return ok, tot

ok, tot = check_hypothesis_A()
print('假设A(v3字库@0,0x20直映): 行匹配 %d/%d (%.1f%%)' % (ok, tot, 100.0 * ok / tot))
# 同位置与"原版字库"对比
ok3 = tot3 = 0
for code in range(0x00, 0xE0):
    band, cell = code // 16, code % 16
    base = 0x2b000 + band * 0x800 + cell * 8
    for r in range(16):
        want = font_orig[base + r * 128: base + r * 128 + 8]
        got = b''
        for k in range(4):
            v = vram_read(cell * 4 + k, 0x20 + band * 16 + r)
            got += bytes(u16_to_4bpp(v))
        tot3 += 1
        if got == want: ok3 += 1
print('假设A(原版字库同位置): 行匹配 %d/%d (%.1f%%)' % (ok3, tot3, 100.0*ok3/tot3))

# 半宽小字库 (文件 0x2a000-0x2b000, 64格 8x16) 在 VRAM y0-0x20?
ok2 = tot2 = 0
for i in range(0x1000):
    a = font_new[0x2a000 + i]
    cx, cy = (i % 0x800) // 2, i // 0x800  # 4bpp: 2字节=4px=2u16? 每8B行=4u16
    # 8x16 小字库: 每行4B=2u16, 64格=256px宽=64格x4px? 简化: 逐u16对比
for i in range(0, 0x1000, 2):
    want = struct.unpack_from('<H', font_new, 0x2a000 + i)[0]
    got = vram_read((i // 2) % 128, (i // 2) // 128)  # y0-0x20
    tot2 += 1
    if want == got:
        ok2 += 1
print('假设B(小字库@0,0): u16匹配 %d/%d' % (ok2, tot2))

# ---- 全 VRAM 签名搜索: 找我们的字模数据在哪 ----
print('\n== 签名搜索: 我们的字模行 (8B) 在 VRAM (按4bpp展开成u16序列) ==')
sigs = []
for ch, code in (('洛', None),):
    pass
# 取几个字的特征行: 洛(高频,在0x01?), 吗, 螺(复杂字), 一(最简单的横)
with open('03_洛克人8/_dbg/mm8/hack_chartable.json', encoding='utf-8') as f:
    import json
    j = json.load(f)
c2ch = {int(k, 16): v for k, v in j['cell2ch'].items()}
ch2cell = {v: k for k, v in c2ch.items()}
for ch in ('洛', '人', '螺', '一'):
    code = ch2cell.get(ch)
    if code is None: continue
    band, cell = code // 16, code % 16
    base = 0x2b000 + band * 0x800 + cell * 8
    # 特征: 第8行 8字节
    sig = font_new[base + 8 * 128: base + 8 * 128 + 8]
    sigs.append((ch, code, sig))
    # 文件行8B -> u16x4: 4bpp PSX 中 8B=4u16, 但文件字节序与VRAM序可能不同, 两种都试
    s16_direct = struct.unpack('<4H', sig)
    s16_swap = struct.unpack('>4H', sig)
    hits_d = hits_s = 0
    first_d = first_s = None
    for y in range(512):
        row0 = y * 1024
        for x in range(1020):
            if (vram_read(x, y), vram_read(x+1, y), vram_read(x+2, y), vram_read(x+3, y)) == s16_direct:
                hits_d += 1
                if first_d is None: first_d = (x, y)
            if (vram_read(x, y), vram_read(x+1, y), vram_read(x+2, y), vram_read(x+3, y)) == s16_swap:
                hits_s += 1
                if first_s is None: first_s = (x, y)
    print('字 %s (格%02x) 行8签名: 直序命中%d %s / 反序命中%d %s' % (
        ch, code, hits_d, first_d, hits_s, first_s))

# ---- 原版字模签名 (确认原版数据在哪, 作对照) ----
for ch, code in (('ロ', 0x6f), ('博', 0xd5)):
    band, cell = code // 16, code % 16
    base = 0x2b000 + band * 0x800 + cell * 8
    sig = font_orig[base + 8 * 128: base + 8 * 128 + 8]
    s16_direct = struct.unpack('<4H', sig)
    first = None; hits = 0
    for y in range(512):
        for x in range(1020):
            if tuple(vram_read(x + k, y) for k in range(4)) == s16_direct:
                hits += 1
                if first is None: first = (x, y)
    print('原版 %s (格%02x) 行8签名: 命中%d %s' % (ch, code, hits, first))

# ---- CLUT 扫描: 找 16 色调色板 (含白+黑+灰阶) ----
print('\n== CLUT 扫描 (5bit色: 0x8000位=STP) ==')
def c5(v):
    r = (v & 31) * 255 // 31
    g = ((v >> 5) & 31) * 255 // 31
    b = ((v >> 10) & 31) * 255 // 31
    return (r, g, b)
found = []
for i in range(0x100000 - 32, -1, -2):
    pal = struct.unpack_from('<16H', vram, i)
    cs = [c5(v) for v in pal]
    # 对话框: 白底黑字灰阶 -> 含接近白(>240,240,240)和黑(<20)和灰
    if any(all(ch > 235 for ch in c) for c in cs) and any(all(ch < 25 for ch in c) for c in cs):
        grays = sum(1 for c in cs if abs(c[0]-c[1]) < 12 and abs(c[1]-c[2]) < 12 and 30 < c[0] < 230)
        if grays >= 3:
            found.append((i // 2, pal))
for xy, pal in found[:12]:
    x, y = xy % 1024, xy // 1024
    print('CLUT @(%d,%d): %s' % (x, y, ' '.join('%04x' % v for v in pal)))

# ---- 字库页可视化 ----
from PIL import Image
img = Image.new('RGB', (1024, 512), (255, 0, 255))
px = img.load()
for y in range(512):
    for x in range(1024):
        r, g, b = c5(vram_read(x, y))
        px[x, y] = (r, g, b)
img.save(os.path.join(DBG, 'vram_运行时.png'))
print('\nVRAM 全图 -> _dbg/vram_运行时.png')
