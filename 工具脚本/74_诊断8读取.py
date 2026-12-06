#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""74_诊断8读取.py —— 读上传清单

用法: python 74_诊断8读取.py <存档.sav>
"""
import struct
import sys
import zstandard as zstd

CTR = 0x800DA718
MAGIC = 0xDEADBEEF
RAM_OFF = 0x1A62


def load_ram(p):
    d = open(p, 'rb').read()
    pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
    dc = zstd.ZstdDecompressor()
    o = dc.decompressobj()
    o.decompress(d[pos:pos + 8 * 1024 * 1024])
    blob = dc.decompressobj().decompress(o.unused_data[:64 * 1024 * 1024])
    return blob[RAM_OFF:RAM_OFF + 0x200000]


def main():
    ram = load_ram(sys.argv[1])
    b = ram[CTR - 0x80000000: CTR - 0x80000000 + 0xD0]
    total = struct.unpack_from('<I', b, 0)[0]
    magic = struct.unpack_from('<I', b, 4)[0]
    big = struct.unpack_from('<I', b, 8)[0]
    print('总调用次数      = %d' % total)
    print('大块上传(h>=64) = %d' % big)
    print('魔数 0xDEADBEEF = %08x  %s' % (magic, '✓ 数据区没人动' if magic == MAGIC
                                        else '✗ 被改写过！数据区不安全'))
    print()
    n = min(big, 16)
    start = 0 if big <= 16 else big % 16
    print('最近 %d 次大块上传（%s）:' % (n, '环形，从索引 %d 起' % start if big > 16 else '顺序'))
    print('  %-4s %-22s %-22s %-10s' % ('#', 'rect@0 (x, y)', 'rect@4 (w, h)', 'src'))
    for k in range(n):
        idx = (start + k) % 16
        off = 0x10 + idx * 12
        r0, r1, src = struct.unpack_from('<III', b, off)
        x, y = r0 & 0xFFFF, (r0 >> 16) & 0xFFFF
        w, h = r1 & 0xFFFF, (r1 >> 16) & 0xFFFF
        print('  %-4d x=%-5d y=%-5d %-10s w=%-5d h=%-5d %08x'
              % (idx, x, y, '', w, h, src))
        if w and h and x + w <= 1024 and y + h <= 512:
            pass
        else:
            print('       ^ 数值不像合法 RECT')
    print()
    # 找覆盖 y=32 的上传
    hits = []
    for k in range(n):
        idx = (start + k) % 16
        r0, r1, src = struct.unpack_from('<III', b, 0x10 + idx * 12)
        y = (r0 >> 16) & 0xFFFF
        h = (r1 >> 16) & 0xFFFF
        if y <= 32 < y + h:
            hits.append((idx, y, h, src))
    if hits:
        print('>> 覆盖 y=32（字库页所在带）的上传:')
        for idx, y, h, src in hits:
            print('   索引 %d: y=%d h=%d → 覆盖到 y=%d, src=%08x' % (idx, y, h, y + h, src))
        print('   ⇒ 字库就在这几块的 src 里，替换它即可')
    else:
        print('>> 没有覆盖 y=32 的上传 ⇒ 这批记录里不含字库')


if __name__ == '__main__':
    main()
