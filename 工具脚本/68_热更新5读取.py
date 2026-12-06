#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""68_热更新5读取.py —— 热更新5（启动读盘+显存中转）全链路诊断

检查：
  · 0x801E4900: +0帧 +4拷贝次数 +8上次帧 +C读盘返回值
  · 0x801E4914 标志A (1=读盘成功 2=失败) / 0x801E4918 标志B (1=中转区已上传)
  · RAM 0x801E8000: 魔数 'MM5F' + 14 条带底行标记
  · 显存 (384,0) 中转区标记 14 条 → 首次 A0 上传是否成功、是否被后续覆盖
  · 显存 (0,32) 字库页标记 14 条 → 显存→显存拷贝是否生效（=屏幕上有没有横线）

用法: python 68_热更新5读取.py <sav文件>
"""
import struct
import sys
import zstandard as zstd

SAV = sys.argv[1]
RAM_OFF = 0x1A62
VRAM_OFF = 0x28215B
LINE = b'\x77' * 128

d = open(SAV, 'rb').read()
pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
dc = zstd.ZstdDecompressor()
o = dc.decompressobj()
o.decompress(d[pos:pos + 8 * 1024 * 1024])
blob = dc.decompressobj().decompress(o.unused_data[:64 * 1024 * 1024])
ram = blob[RAM_OFF:RAM_OFF + 0x200000]
vram = blob[VRAM_OFF:VRAM_OFF + 0x100000]

frames, ups, last, cdret = struct.unpack_from('<IIII', ram, 0x1E4900)
fa, fb = struct.unpack_from('<II', ram, 0x1E4914)
print('帧数=%d  拷贝次数=%d  上次拷贝帧=%d' % (frames, ups, last))
print('读盘返回值 = %d (1=成功 0=失败)' % (cdret - (1 << 32) if cdret >= 0x80000000 else cdret))
print('标志A(读盘) = %d %s   标志B(已上传) = %d' % (
    fa, {1: '成功', 2: '★失败'}.get(fa, '?'), fb))

buf = ram[0x1E8000:0x1E8000 + 0x7004]
print('RAM 暂存魔数 =', buf[0x7000:0x7004].hex(), '(期望 4d4d3546)')

def mk(y, x):
    return vram[y * 2048 + x * 2: y * 2048 + x * 2 + 128] == LINE

s = sum(1 for b in range(14) if mk(b * 16 + 15, 384))
f = sum(1 for b in range(14) if mk(32 + b * 16 + 15, 0))
print('显存中转区(384,0) 标记 %d/14 %s' % (s, '★A0上传成功且存活' if s == 14 else '(未上传或被覆盖)'))
print('字库页(0,32)     标记 %d/14 %s' % (f, '★拷贝生效=屏幕应有横线' if f == 14 else '(拷贝未生效)'))
