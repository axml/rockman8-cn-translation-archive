#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""72_诊断7读取.py —— 读 LoadImage 钩子记录

用法: python 72_诊断7读取.py <存档.sav>
"""
import struct
import sys
import zstandard as zstd

CTR = 0x800DA718
RAM_OFF = 0x1A62


def load_ram(p):
    d = open(p, 'rb').read()
    pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
    if pos < 0:
        raise SystemExit('找不到 zstd 帧')
    dc = zstd.ZstdDecompressor()
    o = dc.decompressobj()
    o.decompress(d[pos:pos + 8 * 1024 * 1024])
    blob = dc.decompressobj().decompress(o.unused_data[:64 * 1024 * 1024])
    return blob[RAM_OFF:RAM_OFF + 0x200000]


def rect(u):
    x = u & 0xFFFF
    y = (u >> 16) & 0xFFFF
    return x, y


def wh(u):
    w = u & 0xFFFF
    h = (u >> 16) & 0xFFFF
    return w, h


def main():
    p = sys.argv[1]
    ram = load_ram(p)
    b = ram[CTR - 0x80000000: CTR - 0x80000000 + 0x60]
    v = struct.unpack('<%dI' % (len(b) // 4), b[:len(b) // 4 * 4])
    print('数据区 %08x' % CTR)
    print('总调用次数          = %d' % v[0])
    print('字库特征匹配次数    = %d  (rect.y==32 且 h>=200)' % v[1])
    print()
    for tag, base in (('第一次匹配', 2), ('最后一次匹配', 0x28 // 4)):
        print('--- %s ---' % tag)
        x, y = rect(v[base + 0])
        w, h = wh(v[base + 1])
        src = v[base + 2]
        seq = v[base + 3]
        print('  rect = x=%d y=%d w=%d h=%d    src = %08x    调用序号 %d' % (x, y, w, h, src, seq))
        if v[1]:
            print('  src 前16字节: %s' % ' '.join('%08x' % q for q in v[base + 4:base + 8]))
            print('              %s' % b[base * 4 + 16: base * 4 + 32].hex())
        print()
    print('--- 第 1 次任意调用 ---')
    x, y = rect(v[0x48 // 4])
    w, h = wh(v[0x4C // 4])
    print('  rect = x=%d y=%d w=%d h=%d    src = %08x' % (x, y, w, h, v[0x50 // 4]))
    print()
    if v[0] == 0:
        print('>> 这个 LoadImage 一次都没被调用 ⇒ 游戏不走这条路（自己写 GP0/DMA 链）')
    elif v[1] == 0:
        print('>> LoadImage 在跑，但没有 y=32 的上传 ⇒ 字库页坐标可能不是 32，')
        print('   或字库走另一个上传函数（0x800D3444）；看上面"第1次任意调用"的 rect 形态')
    else:
        print('>> 命中了！字库上传经过 LoadImage，src 就是数据源地址')
        print('   下一步：把 src 改成我们自己的字模缓冲 → 游戏直接上传我们的字形')


if __name__ == '__main__':
    main()
