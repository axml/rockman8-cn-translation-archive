# -*- coding: utf-8 -*-
"""44_CLUT文字调色板.py — 从 savestate VRAM 找对话文字 CLUT,
并用 v6 实机截图实测 nib7/nib5 的显示颜色"""
import struct, sys, os
import zstandard as zstd

SAV = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/人工数据/6.sav'
SHOT = r'D:/Emulator/PS/DuckStation/screenshots/ロックマン８　メタルヒーローズ 2026-11-03-17-05-27.png'

d = open(SAV, 'rb').read()
pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
dctx = zstd.ZstdDecompressor()
rest = d[pos:]
obj = dctx.decompressobj()
obj.decompress(rest[:8 * 1024 * 1024])
obj2 = dctx.decompressobj()
blob = obj2.decompress(obj.unused_data[:32 * 1024 * 1024])
vram = blob[0x28215b:0x28215b + 0x100000]

# ---- 扫描 16 项 CLUT: 找"文字调色板"候选 ----
# 特征: 含接近白(>=7C00 亮的) + 含黑(0000) + 至少4个灰色项(r=g=b) + 不含大面积怪色
def c5(v):
    r = (v & 31) * 255 // 31
    g = ((v >> 5) & 31) * 255 // 31
    b = ((v >> 10) & 31) * 255 // 31
    return (r, g, b)

cands = []
for addr in range(0, 0x100000 - 32, 2):
    pal = struct.unpack_from('<16H', vram, addr)
    cs = [c5(v & 0x7FFF) for v in pal]
    has_black = any(all(c < 20 for c in x) for x in cs)
    has_white = any(all(c > 235 for c in x) for x in cs)
    grays = sum(1 for x in cs if abs(x[0]-x[1]) < 14 and abs(x[1]-x[2]) < 14 and 20 <= x[0] <= 235)
    if has_black and has_white and grays >= 3:
        # 排除与前一地址重复(滑动窗口同一CLUT多次命中): 记录全部, 事后按 0x20 对齐去重
        cands.append((addr // 2, pal))
# 按 y*1024+x 输出, 限定每 16 色第一个显示
seen = set()
uniq = []
for xy, pal in cands:
    base = xy & ~0xF
    if base in seen:
        continue
    seen.add(base)
    uniq.append((xy, pal))
print('CLUT 候选(去重) %d 个' % len(uniq))
for xy, pal in uniq[:14]:
    x, y = xy % 1024, xy // 1024
    print('@(%4d,%3d):' % (x, y), ' '.join('%04x' % v for v in pal))
    print('   颜色:', ' '.join('%02x%02x%02x%s' % (c5(v & 0x7FFF) + ('*' if v & 0x8000 else '',)) for v in pal))

# ---- 实机截图: 文字区颜色直方图 ----
from PIL import Image
from collections import Counter
img = Image.open(SHOT).convert('RGB')
s = img.width / 1092.0
# v6 截图文字区: 第二行 "听得到吗" 约 (430,140)-(680,180) 于 1092 宽坐标
crop = img.crop((int(430*s), int(140*s), int(680*s), int(185*s)))
cc = Counter(crop.getdata())
print('\n实机截图文字区颜色 TOP12:')
for col, n in cc.most_common(12):
    print('  rgb%02x%02x%02x x%d' % (col + (n,)))
