# -*- coding: utf-8 -*-
"""40_存档VRAM提取.py — 解析 DuckStation savestate (DUCC/zstd)，导出 VRAM / RAM"""
import struct, sys, os
import zstandard as zstd

SAV = '03_洛克人8/人工数据/SLPS-00630_2.sav'
OUT = '03_洛克人8/人工数据'

d = open(SAV, 'rb').read()
assert d[:4] == b'DUCC', 'magic错: %r' % d[:4]

# 头部: magic(4)+version(4)+title(128)+serial(32)+crc(4)+宽(4)+高(4)+...
title = d[8:136].split(b'\x00')[0].decode('utf-8', 'replace')
serial = d[136:168].split(b'\x00')[0].decode('ascii', 'replace')
print('标题:', title, '| 串号:', serial)

# 从 0x13c 附近开始扫 zstd 帧: DuckStation 头后直接是连续压缩数据块
# 先找到第一个 zstd 魔数 28 B5 2F FD
pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
print('首个zstd帧 @', hex(pos))

dctx = zstd.ZstdDecompressor()
chunks = []
rest = d[pos:]
n = 0
while len(rest) > 4:
    obj = dctx.decompressobj()
    try:
        raw = obj.decompress(rest[:4*1024*1024])
    except Exception as e:
        print('帧#%d 解压失败: %s' % (n, e)); break
    used = len(rest) - len(obj.unused_data)
    chunks.append((pos, used, len(raw)))
    pos += used
    rest = obj.unused_data
    n += 1

print('共 %d 个 chunk:' % len(chunks))
for i, (p, c, r) in enumerate(chunks):
    print('  #%02d @%06x csize=%06x dsize=%06x (%dKB)' % (i, p, c, r, r//1024))

# VRAM = 1024*512*2 = 0x100000
for i, (p, c, r) in enumerate(chunks):
    if r == 0x100000:
        raw = dctx.decompress(d[p:p+c])
        open(os.path.join(OUT, 'vram_%d.bin' % i), 'wb').write(raw)
        print('VRAM -> vram_%d.bin' % i)
    elif r == 0x200000:
        raw = dctx.decompress(d[p:p+c])
        open(os.path.join(OUT, 'ram_%d.bin' % i), 'wb').write(raw)
        print('RAM  -> ram_%d.bin' % i)
