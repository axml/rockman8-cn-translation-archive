#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""61_热更新读取.py —— 从 savestate 验证 字模热更新 的执行情况

读取:
  · 计数器 0x801E4900: +0 帧计数, +8 CD读返回值
  · VRAM (0,32)~(256,288): 统计 14 条带底行是否为实线 (我们上传的标记)

用法: python 61_热更新读取.py <sav文件>
"""
import struct
import sys
import zstandard as zstd

SAV = sys.argv[1]
RAM_OFF = 0x1A62          # ★存档 blob 中 RAM 起点（前面是 CPU 状态块）
COUNTER = 0x801E4900
VRAM_OFF = 0x28215B       # ★blob 中 VRAM 起点

d = open(SAV, 'rb').read()
pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
dc = zstd.ZstdDecompressor()
o = dc.decompressobj()
o.decompress(d[pos:pos + 8 * 1024 * 1024])
blob = dc.decompressobj().decompress(o.unused_data[:32 * 1024 * 1024])

ram = blob[RAM_OFF:RAM_OFF + 0x200000]
vram = blob[VRAM_OFF:VRAM_OFF + 0x100000]

frames, cd = struct.unpack_from('<II', ram, COUNTER - 0x80000000)
print('帧计数   = %d' % frames)
print('CD读返回 = %d (15=成功读到15扇区, 0=未尝试, -1=失败)' % (cd - (1 << 32) if cd >= 0x80000000 else cd))

marked = 0
for b in range(14):
    y = 32 + b * 16 + 15
    row = vram[(y * 1024) * 2:(y * 1024) * 2 + 128]
    if row.count(0x77) == 128:
        marked += 1
print('显存带底行实线(标记) %d/14 → %s' % (marked, '★我们上传的数据在显存里' if marked else '尚未上传或已被覆盖'))
