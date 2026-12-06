#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
56_诊断5读取.py —— 读 诊断5 的计数记录

数据块（0x801E4800）：
  +0x00 总调用次数
  +0x04 成功执行绘制次数
  +0x08 GPU 忙超时次数
  +0x0C 最后一次 GPUSTAT
  +0x10 最后一次调用者 ra

用法：python 56_诊断5读取.py <存档.sav> [...]
"""
import struct
import sys

import zstandard as zstd

DATA_VA = 0x801E4800


def load_ram(path):
    d = open(path, 'rb').read()
    pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
    if pos < 0:
        raise SystemExit('没找到 zstd 头: ' + path)
    dc = zstd.ZstdDecompressor()
    o = dc.decompressobj()
    o.decompress(d[pos:pos + 8 * 1024 * 1024])
    blob = dc.decompressobj().decompress(o.unused_data[:32 * 1024 * 1024])
    # ★RAM 起点 = blob+0x1A62（前面是 System/CPU 状态块）；旧代码用 blob[2:] 会整体偏 0x1A60
    return blob[0x1A62:0x1A62 + 0x200000], blob[0x28215b:0x28215b + 0x100000]


def main():
    for p in sys.argv[1:]:
        ram, vram = load_ram(p)
        off = DATA_VA - 0x80000000
        calls, draws, timeouts, gpustat, ra = struct.unpack_from('<5I', ram, off)
        print('=== %s' % p)
        print('  钩子调用次数 = %d' % calls)
        print('  实际绘制次数 = %d' % draws)
        print('  GPU忙(超时)  = %d' % timeouts)
        print('  最后GPUSTAT  = 0x%08x  (bit26 IDLE=%d bit28 WFEP=%d bit24 IRQ=%d bit25 DREQ=%d)'
              % (gpustat, (gpustat >> 26) & 1, (gpustat >> 28) & 1, (gpustat >> 24) & 1, (gpustat >> 25) & 1))
        print('  最后调用者ra = 0x%08x' % ra)
        # 顺便看 VRAM 的 (160,120) / (160,360) 区域是否有纯红
        def px(x, y):
            return struct.unpack_from('<H', vram, (y * 1024 + x) * 2)[0]

        for (x0, y0) in ((160, 120), (160, 360)):
            n = 0
            for y in range(y0, y0 + 32, 4):
                for x in range(x0, x0 + 32, 4):
                    if px(x, y) == 0x001F:
                        n += 1
            print('  VRAM(%d,%d) 抽样纯红 = %d/64' % (x0, y0, n))


if __name__ == '__main__':
    main()
