#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""82_验证8a读取.py —— 判读静态扩容验证 8a 的即时存档

读三件事：
  A. 计数器 0x800F6CA0 —— UV 代码洞被调用次数（>0 = 补丁链路活着）
  B. 代码洞 0x800F6C60 前 16 字 —— 是否仍完整（全零/被改 = 被游戏覆盖）
  C. 两个补丁点 + 代码洞首字回读 —— 确认 exe 加载正常

判读矩阵：
  计数>0 + 代码洞完整 + 文字错位  → ★★ 扩容索引机制成立，进入上传阶段
  计数>0 + 代码洞完整 + 文字正常  → 0x200 标记没进 a1，或 U 改动被后续覆盖
  计数=0 + 代码洞完整            → UV 补丁点没被执行（文字不走 0x800FB6DC）
  代码洞被覆盖/黑屏              → exe 零区不可常驻，改走 126KB 洞 + 搬运器

用法: python 82_验证8a读取.py <存档.sav>
"""
import struct
import sys
import zstandard as zstd

CAVE_VA = 0x800F6C60
COUNT_VA = 0x800F6CA0
PATCH_ORI_VA = 0x80103D40
PATCH_UV_VA = 0x800FB6DC

EXPECT = [0x3C08A00F, 0x8D096CA0, 0x25290001, 0xAD096CA0,
          0x30C2000F, 0x00021100, 0x34010200, 0x14A10002,
          0x00000000, 0x24420010, 0xA082000C, 0x30C200F0,
          0x24420020, 0xA082000D, 0x0803EDBC, 0x00000000]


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
    print('  → %s' % ('★ 补丁链路活着' if cnt > 0 else '✗ 代码洞从未执行'))

    print('== B 代码洞 0x%08x 完整性 ==' % CAVE_VA)
    got = [w(ram, CAVE_VA + i * 4) for i in range(16)]
    bad = [i for i, (g, e) in enumerate(zip(got, EXPECT)) if g != e]
    for i, (g, e) in enumerate(zip(got, EXPECT)):
        print('  +%02x : 0x%08x %s' % (i * 4, g, '' if g == e else '  ← 期望 0x%08x' % e))
    if not bad:
        print('  ★ 16 条指令完整无损（exe 零区可常驻）')
    else:
        print('  ✗ %d 处被改写: %s' % (len(bad), [hex(CAVE_VA + i * 4) for i in bad]))

    print('== C 补丁点回读 ==')
    print('  0x%08x = 0x%08x  %s' % (PATCH_ORI_VA, w(ram, PATCH_ORI_VA),
          'OK(0x200)' if w(ram, PATCH_ORI_VA) == 0x36700200 else '✗ 非预期'))
    print('  0x%08x = 0x%08x  %s' % (PATCH_UV_VA, w(ram, PATCH_UV_VA),
          'OK(j cave)' if (w(ram, PATCH_UV_VA) >> 26) == 0x02 else '✗ 非预期'))

    print('== D 判读 ==')
    is8a = (w(ram, PATCH_ORI_VA) == 0x36700200 and
            (w(ram, PATCH_UV_VA) >> 26) == 0x02)
    if not is8a:
        print('  ⚠ 这份存档不是 8a 验证镜像（补丁点仍是原版），以上 A/B 结果无意义。')
        print('     请用 成品_静态扩容验证8a/Rockman 8 (CN).cue 启动后重新存档。')
        return
    if cnt > 0 and not bad:
        print('  ★★ UV 重算 + 0x200 页标记链路成立。')
        print('     若实机文字整体错开一列 → 索引机制完全可用，可进入上传阶段。')
        print('     若文字完全正常 → 高字节 0x02 未进入 a1，需查网格条目传递。')
    elif cnt == 0 and not bad:
        print('  UV 补丁点没被调用；检查 16px 路径是否走 0x800FB6DC。')
    else:
        print('  exe 零区不可常驻 → 下一版改用 126KB 洞 + PC0 搬运器。')


if __name__ == '__main__':
    main()
