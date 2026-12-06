#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""86_监听8c读取.py —— 判读「第二个上传实现 0x800D34F8」的开机首批调用

读三件事：
  A. 钩点回读 —— 确认这是 8c 镜像
  B. head 0x800D8500 —— 已记录的调用条数（写满 32 即止）
  C. 32 槽 × 16B —— {RECT指针, x|y, w|h, ra调用者}

判读：
  出现 x<256 且 y<300 的 RECT → ★字库页上传包实锤；
     拿 ra 回 exe 反汇编，就能定位「谁构造了字库 RECT」→ 上传链打通。
  全是 x>=320 / y480 之类 → 这条通道也只管贴图/CLUT，
     字库走第三条路 → 转「自建 GPU 命令包挂进 OT 代传」方案。
  head=0 → 0x800D34F8 在开机路径上没被调用，需改挂 0x800D355C/0x800D3594。

用法: python 86_监听8c读取.py <存档.sav>
"""
import struct
import sys
from collections import Counter
import zstandard as zstd

HOOK_VA = 0x800D34F8
CAVE_VA = 0x800D8464
HEAD_VA = 0x800D8500
SLOT_VA = 0x800D8520
NSLOT = 32
ORI_ORIG = 0x36700100
UV_ORIG = 0x00021100


def load_ram(p):
    d = open(p, 'rb').read()
    pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
    assert pos > 0, '不是 DuckStation zstd 存档'
    dc = zstd.ZstdDecompressor()
    o = dc.decompressobj()
    o.decompress(d[pos:pos + 8 * 1024 * 1024])
    o2 = dc.decompressobj()
    blob = o2.decompress(o.unused_data[:64 * 1024 * 1024])
    return blob[0x1A62:0x1A62 + 0x200000]


def w(ram, va):
    return struct.unpack_from('<I', ram, va - 0x80000000)[0]


def main():
    ram = load_ram(sys.argv[1])
    print('== A 镜像识别 ==')
    hook = w(ram, HOOK_VA)
    ori = w(ram, 0x80103D40)
    uv = w(ram, 0x800FB6DC)
    is8c = ((hook >> 26) == 0x02 and
            (hook & 0x03FFFFFF) == ((CAVE_VA >> 2) & 0x03FFFFFF) and
            ori == ORI_ORIG and uv == UV_ORIG)
    print('  0x%08x = 0x%08x (j cave)  条目点=0x%08x  UV点=0x%08x' %
          (HOOK_VA, hook, ori, uv))
    print('  → %s' % ('★ 是 8c 监听镜像' if is8c else '✗ 不是 8c 镜像，以下结果无意义'))
    if not is8c:
        return

    print('== B head 0x%08x ==' % HEAD_VA)
    head = w(ram, HEAD_VA)
    print('  已记录调用数 = %d %s' % (head, '（已达上限 32，首批留档）' if head >= NSLOT else ''))
    n = min(head, NSLOT)

    print('== C 槽记录（按调用顺序）==')
    rows = []
    for i in range(n):
        b = ram[SLOT_VA - 0x80000000 + i * 16:
                  SLOT_VA - 0x80000000 + i * 16 + 16]
        ptr, xy, wh, ra = struct.unpack('<4I', b)
        x, y = struct.unpack('<2h', struct.pack('<I', xy))
        ww, hh = struct.unpack('<2h', struct.pack('<I', wh))
        font = (0 <= x < 256 and 0 <= y < 300)
        rows.append((i, ptr, x, y, ww, hh, ra, font))
        print('  [%02d] RECT@0x%08x  {%4d,%4d,%4d,%4d}  ra=0x%08x %s' %
              (i, ptr, x, y, ww, hh, ra, '  ★字库页!' if font else ''))
    if n == 0:
        print('  （无记录）')

    print('== D 统计 ==')
    print('  RECT 尺寸分布:', Counter((r[2], r[3], r[4], r[5]) for r in rows).most_common(8))
    print('  调用者 ra 分布:', [('0x%08x' % k, v) for k, v in
                            Counter(r[6] for r in rows).most_common(8)])
    f = [r for r in rows if r[7]]
    print('  ★ 字库页窗口 (x<256, y<300) 命中 = %d 条' % len(f))

    print('== E 判读 ==')
    if f:
        print('  ★★ 抓到字库页上传包！这就是 7v 漏掉的第二条通道。')
        print('     下一步：拿 ra=%s 回 exe 反汇编，定位构造该 RECT 的代码，' %
              ('/'.join('0x%08x' % r[6] for r in f[:3])))
        print('     即可把目标矩形扩到 VRAM 空闲区 x384~575 × y0~255（上传链打通）。')
    elif n > 0:
        print('  这条通道记录的都是贴图/CLUT 上传，没有字库页。')
        print('  → 字库走第三条路；转「自建 GPU 命令包挂进 OT 代传」方案。')
    else:
        print('  0x800D34F8 开机路径上没被调用 → 改挂 0x800D355C / 0x800D3594。')


if __name__ == '__main__':
    main()
