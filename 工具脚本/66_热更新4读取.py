#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""66_热更新4读取.py —— 从 savestate 看 热更新4（显存中转版）跑到哪一步

检查四样东西：
  1. 计数器 0x800DA7E0: 帧数 / VRAM→VRAM 上传次数 / 上次上传帧号
  2. 显存中转区 (384,0)~(447,223)：14 条带底行是否 0x77 实线
     → 启动时的 A0 上传是否成功、且之后没被游戏覆盖
  3. 字库页 (0,32)：14 条带底行是否实线 → VRAM→VRAM 拷贝是否生效
  4. RAM 内嵌字模 0x8017C000 是否仍被游戏清零（仅供参考，本版不再依赖它）

用法: python 66_热更新4读取.py <sav文件>
"""
import struct
import sys
import zstandard as zstd

SAV = sys.argv[1]
RAM_OFF = 0x1A62
VRAM_OFF = 0x28215B
COUNTER = 0x800DA7E0          # blob RAM 内偏移 = 0xDA7E0
FONT_VA = 0x8017C000
STAGE_X, ROWS = 384, 224

d = open(SAV, 'rb').read()
pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
dc = zstd.ZstdDecompressor()
o = dc.decompressobj()
o.decompress(d[pos:pos + 8 * 1024 * 1024])
blob = dc.decompressobj().decompress(o.unused_data[:64 * 1024 * 1024])
ram = blob[RAM_OFF:RAM_OFF + 0x200000]
vram = blob[VRAM_OFF:VRAM_OFF + 0x100000]

frames, ups, last = struct.unpack_from('<III', ram, COUNTER - 0x80000000)
print('帧计数          = %d' % frames)
print('VRAM拷贝上传次数 = %d' % ups)
print('上次上传帧号     = %d' % last)

LINE = b'\x77' * 128

def row_bytes(y, x_px):
    return vram[y * 2048 + x_px * 2: y * 2048 + x_px * 2 + 128]

mk_stage = sum(1 for b in range(14) if row_bytes(b * 16 + 15, STAGE_X) == LINE)
mk_font = sum(1 for b in range(14) if row_bytes(32 + b * 16 + 15, 0) == LINE)
print('显存中转区(384,0) 标记 %d/14 → %s' % (mk_stage, '★启动 A0 上传成功且存活' if mk_stage == 14 else '启动上传失败或被游戏覆盖'))
print('字库页(0,32)    标记 %d/14 → %s' % (mk_font, '★VRAM→VRAM 拷贝生效' if mk_font == 14 else '拷贝没生效或被覆盖'))

font = ram[FONT_VA - 0x80000000:FONT_VA - 0x80000000 + 0x7000]
print('RAM 内嵌字模 非零字节 %d/28672（被游戏清零是已知现象，本版不依赖）' % sum(1 for x in font if x))
