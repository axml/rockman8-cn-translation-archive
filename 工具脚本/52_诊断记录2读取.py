#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
52_诊断记录2读取.py —— 读诊断版2记录的上传调用者

用法：python 52_诊断记录2读取.py <savestate>

输出三部分：
  总调用次数 / A 组（前 8 次任意目标）/ B 组（目标落在字库页区域）
  RA 是返回地址，RA-4 就是 jal 指令地址（即调用者）
"""
import struct
import sys

import zstandard as zstd

ACNT_VA = 0x800DC120
BCNT_VA = 0x800DC124
TOTCNT_VA = 0x800DC128
ABUF_VA = 0x800DC130
BBUF_VA = 0x800DC1B0
NSLOT = 8


def load_ram(path):
    d = open(path, 'rb').read()
    pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
    assert pos >= 0, '找不到 zstd 帧'
    dc = zstandard_loader()
    rest = d[pos:]
    o1 = dc.decompressobj()
    o1.decompress(rest[:8 * 1024 * 1024])
    o2 = dc.decompressobj()
    blob = o2.decompress(o1.unused_data[:32 * 1024 * 1024])
    return blob[2:2 + 0x200000]          # ★ blob 起点 +2 才是 RAM


def zstandard_loader():
    return zstd.ZstdDecompressor()


def main():
    ram = load_ram(sys.argv[1])

    def u32(va):
        return struct.unpack_from('<I', ram, va - 0x80000000)[0]

    tot, an, bn = u32(TOTCNT_VA), u32(ACNT_VA), u32(BCNT_VA)
    print('总调用次数 = %d   A组记录 = %d   B组(字库页)记录 = %d' % (tot, an, bn))
    print()

    if tot == 0:
        print('结论：钩子未执行 —— 不是诊断版2 跑的存档，或补丁未生效')
        return

    def dump(tag, base, n):
        if n == 0:
            print('%s：无记录' % tag)
            return
        print('%s：' % tag)
        print('  %-10s %-10s %-22s %s' % ('RA', 'jal 处', '目标 xy', 'wh'))
        for i in range(min(n, NSLOT)):
            ra, xy, wh = struct.unpack_from('<3I', ram, base - 0x80000000 + i * 16)
            x, y = xy & 0xFFFF, xy >> 16
            w, h = wh & 0xFFFF, wh >> 16
            print('  %08x   %08x   x=%-4d y=%-4d      w=%-4d h=%-4d'
                  % (ra, (ra - 4) & 0xFFFFFFFF, x, y, w, h))
        print()

    dump('A 组（前 8 次调用）', ABUF_VA, an)
    dump('B 组（落在字库页 x<256, 0x20<=y<0x200）', BBUF_VA, bn)

    if bn == 0:
        print('★ 字库上传不走这个辅助函数（或目标坐标写法与预期不同）')


if __name__ == '__main__':
    main()
