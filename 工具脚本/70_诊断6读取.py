#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""70_诊断6读取.py —— 读诊断6（RAM 扫字模）结果

用法: python 70_诊断6读取.py <存档.sav>
"""
import struct
import sys
import zstandard as zstd

RAM_OFF = 0x1A62
CTR = 0x1E4900


def load_ram(path):
    d = open(path, 'rb').read()
    pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
    dc = zstd.ZstdDecompressor()
    o = dc.decompressobj()
    o.decompress(d[pos:pos + 8 * 1024 * 1024])
    blob = dc.decompressobj().decompress(o.unused_data[:64 * 1024 * 1024])
    return blob[RAM_OFF:RAM_OFF + 0x200000], blob


def main():
    ram, blob = load_ram(sys.argv[1])
    frame, hits, sweeps = struct.unpack_from('<III', ram, CTR)
    ptr, done = struct.unpack_from('<II', ram, CTR + 0x20)
    print('帧数       = %d %s' % (frame, '(钩子没跑!)' if frame == 0 else ''))
    print('扫描遍数   = %d （每遍约 0.7 秒，全 RAM = 0x800C0000~0x801FFFE0）' % sweeps)
    print('扫描指针   = %08x' % (0x80000000 + ptr) if ptr else '扫描指针   = 未开始')
    print('done       = %d %s' % (done, '(已停扫)' if done else ''))
    print('命中数     = %d' % hits)
    for i in range(4):
        a, fr = struct.unpack_from('<II', ram, CTR + 0x24 + 8 * i)
        if a:
            print('  命中%d: 地址 %08x  帧 %d' % (i, a, fr))
    if hits == 0 and done == 0:
        print()
        print('>> 无命中且仍在扫：正常继续玩（进关卡、开对话框、过关），多存几个不同时机的档')
        print('>> 若扫了很多遍仍无命中 ⇒ 字库不经 RAM 整块缓存（分块流式），需要换签名再试')
    if hits:
        print()
        print('>> 把命中地址报给 AI：这些地址就是游戏放字库（或含字库的容器）的位置')


if __name__ == '__main__':
    main()
