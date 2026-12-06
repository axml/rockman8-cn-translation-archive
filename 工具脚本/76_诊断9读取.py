#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""76_诊断9读取.py —— 读"字库上传调用者"诊断结果

用法: python 76_诊断9读取.py <存档.sav>

输出：最近 8 次 LoadImage 调用的 (rect.x, rect.y, w, h, src, ra)
      ra = 调用 LoadImage 的那条 jal 的下一条指令地址 —— 顺藤摸代码用
"""
import struct
import sys

import zstandard as zstd

CTR = 0x800DA718
MAGIC = 0xDEADBEEF
RING = 8
RAM_OFF = 0x1A62


def load_ram(p):
    d = open(p, 'rb').read()
    pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
    if pos < 0:
        raise SystemExit('找不到 zstd 帧，可能不是 DuckStation 即时存档')
    dc = zstd.ZstdDecompressor()
    o = dc.decompressobj()
    o.decompress(d[pos:pos + 8 * 1024 * 1024])
    blob = dc.decompressobj().decompress(o.unused_data[:64 * 1024 * 1024])
    return blob[RAM_OFF:RAM_OFF + 0x200000]


def main():
    ram = load_ram(sys.argv[1])
    b = ram[CTR - 0x80000000: CTR - 0x80000000 + 0x10 + RING * 16]
    total, hits, rc, magic = struct.unpack_from('<4I', b, 0)
    print('总调用次数        = %d' % total)
    print('rect.y==32 命中   = %d  %s' % (hits, '（字库页，就是要找的那个）' if hits else '（这次没开对话？）'))
    print('环形写入计数      = %d' % rc)
    print('魔数              = %08x  %s' % (magic, 'OK' if magic == MAGIC else '被改写，数据区不安全'))
    print()

    n = min(rc, RING)
    start = 0 if rc <= RING else rc % RING
    rows = []
    for k in range(n):
        idx = (start + k) % RING
        off = 0x10 + idx * 16
        xy, wh, src, ra = struct.unpack_from('<4I', b, off)
        x, y = xy & 0xFFFF, (xy >> 16) & 0xFFFF
        w, h = wh & 0xFFFF, (wh >> 16) & 0xFFFF
        x = x - 0x10000 if x >= 0x8000 else x
        y = y - 0x10000 if y >= 0x8000 else y
        rows.append((idx, x, y, w, h, src, ra))

    print('最近 %d 次 LoadImage 调用（按时间顺序）:' % n)
    print('  %-3s %-18s %-12s %-10s %-10s' % ('idx', 'rect(x,y,w,h)', 'src', 'ra', '备注'))
    for idx, x, y, w, h, src, ra in rows:
        note = ''
        if y == 32 and w >= 32:
            note = '<< 字库页！'
        elif h >= 64:
            note = '大块'
        print('  %-3d (%4d,%4d,%3d,%3d)  %08x   %08x  %s' % (idx, x, y, w, h, src, ra, note))
    print()
    font = [r for r in rows if r[2] == 32 and r[3] >= 32]
    if font:
        idx, x, y, w, h, src, ra = font[-1]
        print('★ 字库上传：rect=(%d,%d,%d,%d)  src=%08x  调用者 ra=%08x' % (x, y, w, h, src, ra))
        print('  下一步：反汇编 ra 附近，找字库从光盘读入的代码段')
        # 看看 src 处内容是否像字库（前 16 字节）
        seg = ram[src - 0x80000000: src - 0x80000000 + 16] if 0x80000000 <= src < 0x80200000 else b''
        if seg:
            print('  src 前16字节: %s' % seg.hex())
    else:
        print('没有 y==32 的上传 —— 请确认存档时对话框正处于显示状态')


if __name__ == '__main__':
    main()
