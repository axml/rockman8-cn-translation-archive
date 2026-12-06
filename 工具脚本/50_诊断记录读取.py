#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
50_诊断记录读取.py —— 解析"诊断版镜像"写下的高块上传记录

用法： python 50_诊断记录读取.py <savestate>

输出：
  计数器 = 共发生多少次"高度>=0xE0 的上传"
  每条记录：RA（调用者返回地址）、调用点（RA-4 的代码偏移）、wh（宽/高）
"""
import struct
import sys

import zstandard as zstd

COUNTER_VA = 0x800DC0F0
BUF_VA = 0x800DC100
NSLOT = 32
CODE0 = 0x800C1A60


def ram_of(path):
    d = open(path, 'rb').read()
    pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
    if pos < 0:
        raise SystemExit('不是 DuckStation 即时存档（找不到 zstd 帧头）')
    dc = zstd.ZstdDecompressor()
    rest = d[pos:]
    o1 = dc.decompressobj()
    o1.decompress(rest[:8 * 1024 * 1024])
    o2 = dc.decompressobj()
    blob = o2.decompress(o1.unused_data[:32 * 1024 * 1024])
    return blob[2:2 + 0x200000]          # ★ blob 起点偏离 RAM 2 字节


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    ram = ram_of(sys.argv[1])
    cnt = struct.unpack_from('<I', ram, COUNTER_VA - 0x80000000)[0]
    print('计数器（高块上传次数）=', cnt)
    if cnt == 0:
        print('没有任何记录 → 说明字库不是以"高度>=0xE0"的矩形上传的')
        return
    print()
    print('顺序  RA         调用点(code)  wh        w    h')
    start = max(0, cnt - NSLOT)
    for n in range(start, cnt):
        i = n & (NSLOT - 1)
        off = BUF_VA - 0x80000000 + i * 8
        ra, wh = struct.unpack_from('<II', ram, off)
        if ra == 0 and wh == 0:
            continue
        w = wh & 0xFFFF
        h = wh >> 16
        print('%4d  %08x   %+7x      %08x  %4d %4d' %
              (n, ra, (ra - 4 - CODE0) if ra else 0, wh, w, h))


if __name__ == '__main__':
    main()
