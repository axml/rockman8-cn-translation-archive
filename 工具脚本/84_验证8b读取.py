#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""84_验证8b读取.py —— 判读静态扩容验证 8b 的即时存档

判读五件事：
  A. 计数器 0x800D84A0 —— UV 代码洞调用次数（>0 = 劫持链路活着）
  B. 代码洞 0x800D8460 前 14 字 —— 是否完整（全零 = 落点又被清/覆写）
  C. 两个补丁点回读 —— 确认这是 8b 镜像（ori 保持原版 0x100、UV 为 j 新洞）
  D. 防崩保险钉 5 处 —— 是否还在（万一洞被抹，CPU 靠它安全返回）
  E. crt0 清零区 0x800F05E0~0x800F75B0 实证 —— 解释 8a 为何死机

判读矩阵：
  计数>0 + 洞完整 + 文字错开一列 → ★★ UV 可劫持/可重算/洞常驻，进入「页2 标记 + 上传」
  计数>0 + 洞完整 + 文字正常      → U 改动被后续代码覆盖，需查 SPRT 写入链
  计数=0 + 洞完整                  → 16px 路径不走 0x800FB6DC（对话文字走 8px 路径）
  洞全零                           → 落点仍不可常驻；但防崩钉应让游戏「正常但文字不变」

用法: python 84_验证8b读取.py <存档.sav>
"""
import struct
import sys
import zstandard as zstd

CAVE_VA = 0x800D8460
COUNT_VA = 0x800D84A0
PATCH_ORI_VA = 0x80103D40
PATCH_UV_VA = 0x800FB6DC
BSS_LO, BSS_HI = 0x800F05E0, 0x800F75B0
ORI_ORIG = 0x36700100          # ori s0,s3,0x100（8b 保持原版）
J_CAVE = 0x08036118            # j 0x800D8460
J_RET = 0x0803EDBC             # j 0x800FB6F0 (jr ra)

EXPECT = [0x3C08A00D, 0x350884A0, 0x8D090000, 0x25290001,
          0xAD090000, 0x30C2000F, 0x00021100, 0x24420010,
          0xA082000C, 0x30C200F0, 0x24420020, 0xA082000D,
          J_RET, 0x00000000]
GUARD_OFFS = (0x80, 0xC0, 0x100, 0x180, 0x200)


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

    print('== A 计数器 0x%08x ==' % COUNT_VA)
    cnt = w(ram, COUNT_VA)
    print('  UV 代码洞调用次数 = %d (0x%08x)' % (cnt, cnt))
    print('  → %s' % ('★ 劫持链路活着，洞被执行' if cnt > 0 else '✗ 代码洞从未执行'))

    print('== B 代码洞 0x%08x 完整性（%d 条） ==' % (CAVE_VA, len(EXPECT)))
    got = [w(ram, CAVE_VA + i * 4) for i in range(len(EXPECT))]
    bad = [i for i, (g, e) in enumerate(zip(got, EXPECT)) if g != e]
    for i, (g, e) in enumerate(zip(got, EXPECT)):
        print('  +%02x : 0x%08x %s' % (i * 4, g, '' if g == e else '  ← 期望 0x%08x' % e))
    if not bad:
        print('  ★ 14 条指令完整无损（新落点可常驻）')
    elif all(g == 0 for g in got):
        print('  ✗ 整段全零 → 落点被开机清零/覆写（8a 的老问题）')
    else:
        print('  ✗ %d 处被改写: %s' % (len(bad), [hex(CAVE_VA + i * 4) for i in bad]))

    print('== C 补丁点回读（确认是 8b 镜像） ==')
    o = w(ram, PATCH_ORI_VA)
    u = w(ram, PATCH_UV_VA)
    print('  0x%08x = 0x%08x  %s' % (PATCH_ORI_VA, o,
          'OK(原版 0x100)' if o == ORI_ORIG else '✗ 非预期'))
    print('  0x%08x = 0x%08x  %s' % (PATCH_UV_VA, u,
          'OK(j 新洞)' if u == J_CAVE else '✗ 非预期'))
    is8b = (o == ORI_ORIG and u == J_CAVE)

    print('== D 防崩保险钉 ==')
    gok = 0
    for off in GUARD_OFFS:
        v = w(ram, CAVE_VA + off)
        good = (v == J_RET)
        gok += good
        print('  +%03x : 0x%08x %s' % (off, v, 'OK' if good else '✗'))
    print('  %d/%d 条完好' % (gok, len(GUARD_OFFS)))

    print('== E crt0 清零区实证（8a 死因） ==')
    seg = ram[BSS_LO - 0x80000000:BSS_HI - 0x80000000]
    nz = sum(1 for x in seg if x)
    print('  0x%08x~0x%08x 共 %d B，运行时非零 %d B' % (BSS_LO, BSS_HI, len(seg), nz))
    print('  （开机被整片清零；游戏随后只写入少量运行时变量 → 8a 代码洞必然变 nop）')

    print('== F 判读 ==')
    if not is8b:
        print('  ⚠ 这份存档不是 8b 镜像，以上 A/B/D 结果无意义。请用 8b 的 cue 重新存档。')
        return
    if cnt > 0 and not bad:
        print('  ★★ UV 劫持 + 代码洞常驻 + U 可改写，三项全部成立。')
        print('     若实机文字整体错开一列 → 索引机制完全可用，可进入「页2 标记 + 上传」阶段。')
        print('     若文字完全正常 → U 写入被后续 SPRT 构造覆盖，需查 0x800FB6F8 之后的链。')
    elif cnt == 0 and not bad:
        print('  洞完整但没被调用 → 对话文字可能走 8px 路径（高字节=0），UV 分支没进来。')
        print('  下一步：把补丁点改到 8px 路径，或检查网格条目高字节实际值。')
    elif all(g == 0 for g in got):
        print('  落点仍不可常驻。但防崩钉 %d 条完好 → 游戏应「正常但文字不变」而非死机。' % gok)
    else:
        print('  洞被部分改写，需换落点（优先 0x800DB180 / 0x800DFDDC 备选）。')


if __name__ == '__main__':
    main()
