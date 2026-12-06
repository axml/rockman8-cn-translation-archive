#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""63_热更新2读取.py —— 从 savestate 看 热更新2 跑得怎么样

读:
  · 计数器 0x801E4900: +0 帧计数, +4 GP0 上传次数
  · 字模落点 0x8017C000 是否被游戏覆盖（应为我们的数据：每带底行 0x77×128）
  · VRAM (0,32) 起 224 行：统计 14 条带底行是否实线（= 我们的上传在显存里）

用法: python 63_热更新2读取.py <sav文件>
"""
import struct
import sys
import zstandard as zstd

SAV = sys.argv[1]
RAM_OFF = 0x1A62
COUNTER = 0x801E4900
FONT_VA = 0x8017C000
VRAM_OFF = 0x28215B

d = open(SAV, 'rb').read()
pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
dc = zstd.ZstdDecompressor()
o = dc.decompressobj()
o.decompress(d[pos:pos + 8 * 1024 * 1024])
blob = dc.decompressobj().decompress(o.unused_data[:64 * 1024 * 1024])

ram = blob[RAM_OFF:RAM_OFF + 0x200000]
vram = blob[VRAM_OFF:VRAM_OFF + 0x100000]

frames, ups, last = struct.unpack_from('<III', ram, COUNTER - 0x80000000)
print('帧计数     = %d' % frames)
print('GP0 上传次数 = %d  %s' % (ups, '（钩子在跑）' if frames else '（钩子没跑！）'))
print('上次上传帧号 = %d' % last)

font = ram[FONT_VA - 0x80000000:FONT_VA - 0x80000000 + 0x7000]
bad = 0
for band in range(14):
    off = (band * 16 + 15) * 128
    if font[off:off + 128] != b'\x77' * 128:
        bad += 1
print('RAM 字模标记行 %d/14 完好 %s' % (14 - bad, '★内嵌数据存活' if bad == 0 else '（被游戏覆盖）'))

marked = 0
for band in range(14):
    y = 32 + band * 16 + 15
    row = vram[(y * 1024) * 2:(y * 1024) * 2 + 128]
    if row == b'\x77' * 128:
        marked += 1
print('VRAM 带底行实线 %d/14 → %s' % (marked, '★上传生效（字模已在显存）' if marked else '显存里不是我们的数据'))
