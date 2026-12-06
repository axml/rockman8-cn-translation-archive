#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""78_POC2读取.py —— 动态字格POC2 存档取证

用法: python 78_POC2读取.py <存档.sav>

判读：
  A crt0补丁在RAM / B 钩子在RAM / C 常驻区代码=镜像 / D 字模=镜像
  E BSS清零是否停在0x6c54 / F 主BSS已清零
  G GPU队列指针 / H LoadImage硬件指针表 / I LoadImage总调用计数(diag9数据区)
  K 常驻区RAM与镜像逐字节比对（检测运行时改写）
"""
import struct
import sys

import zstandard as zstd

RAM_OFF = 0x1A62
BASE = '03_洛克人8/成品_动态字格POC2/Rockman 8 (CN) (Track 1).bin'
EXE_LBA, SEC, USER = 23, 2352, 24
LINK = 0x800C0000

CAVE_VA = 0x800F6C60
DATA_VA = 0x800F6F00


def load_full(p):
    d = open(p, 'rb').read()
    pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
    if pos < 0:
        raise SystemExit('找不到 zstd 帧')
    dc = zstd.ZstdDecompressor()
    o = dc.decompressobj()
    out1 = o.decompress(d[pos:pos + 8 * 1024 * 1024])
    rest = o.unused_data
    blob2 = b''
    if rest[:4] == b'\x28\xb5\x2f\xfd':
        o2 = dc.decompressobj()
        blob2 = o2.decompress(rest[:64 * 1024 * 1024]) + o2.flush()
    return blob2[RAM_OFF:RAM_OFF + 0x200000], out1


def rd_img(off, n):
    f = open(BASE, 'rb')
    buf = bytearray()
    while len(buf) < n:
        s = EXE_LBA + off // 2048
        wi = off % 2048
        take = min(n - len(buf), 2048 - wi)
        f.seek(s * SEC + USER + wi)
        buf += f.read(take)
        off += take
    f.close()
    return bytes(buf)


def main():
    ram, blob1 = load_full(sys.argv[1])
    img = rd_img(0x800, 0x37C00)  # exe 全量

    def rd(va, n=4):
        return ram[va - 0x80000000: va - 0x80000000 + n]

    def w(va):
        return struct.unpack_from('<I', ram, va - 0x80000000)[0]

    # 重建常驻区镜像内容
    sys.path.insert(0, '99_公共/工具')
    import importlib.util as _u
    spec = _u.spec_from_file_location('poc', '99_公共/工具/77_动态字格POC.py')
    poc = _u.module_from_spec(spec)
    spec.loader.exec_module(poc)
    words, labels = poc.build_disp()
    cave_img = struct.pack('<%dI' % len(words), *words)
    glyph_img = poc.make_glyphs()

    print('== A crt0 BSS终点补丁 (0x800C0B48) ==')
    print('  RAM: %08x  期望 24636c54  %s' % (w(0x800C0B48), 'OK' if w(0x800C0B48) == 0x24636C54 else '✗'))
    print('== B 派发钩 (0x800D5E44) ==')
    print('  RAM: %08x %08x  期望 0801d918 00000000  %s'
          % (w(0x800D5E44), w(0x800D5E48),
             'OK' if w(0x800D5E44) == 0x0801D918 and w(0x800D5E48) == 0 else '✗'))
    print('== C 常驻区代码 (%d字) ==' % len(words))
    cave_ram = rd(CAVE_VA, len(cave_img))
    print('  与镜像 %s' % ('一致' if cave_ram == cave_img else '✗ 不一致!'))
    if cave_ram != cave_img:
        for i in range(0, len(cave_img), 4):
            a = struct.unpack_from('<I', cave_ram, i)[0]
            b = struct.unpack_from('<I', cave_img, i)[0]
            if a != b:
                print('    +%03x RAM=%08x IMG=%08x' % (i, a, b))
    print('== D 字模 (0x800F6F00, 768B) ==')
    gl = rd(DATA_VA, 768)
    print('  与镜像 %s  非零字节=%d' % ('一致' if gl == glyph_img else '✗ 不一致!', sum(1 for x in gl if x)))
    print('== E BSS尾 0x800F7200~0x800F75B0 是否全零 ==')
    seg = rd(0x800F7200, 0x800F75B0 - 0x800F7200)
    nz = [i for i, x in enumerate(seg) if x]
    print('  %s  非零点 %d 个 %s' % ('全零' if not nz else '✗ 有数据', len(nz),
                                    ('首个@+%x' % nz[0]) if nz else ''))
    print('== F 主BSS 0x800F05E0~0x800F6C54 清零情况 ==')
    seg = rd(0x800F05E0, 0x800F6C54 - 0x800F05E0)
    nz = sum(1 for x in seg if x)
    print('  非零字节 = %d / %d  %s' % (nz, len(seg), '（已清零）' if nz == 0 else '（有残留=游戏写过=crt0跑过）'))
    print('== G GPU队列指针 ==')
    print('  head 0x800DB14C = %08x   tail 0x800DB148 = %08x' % (w(0x800DB14C), w(0x800DB148)))
    print('== H LoadImage 硬件指针表 ==')
    for va in (0x800E3114, 0x800E3118, 0x800E311C, 0x800E3120, 0x800E3124):
        print('  *(%08x) = %08x' % (va, w(va)))
    print('== I LoadImage 总调用计数 (0x800DA718) ==')
    total = w(0x800DA718)
    print('  total = %d   %s' % (total, '游戏调用过 LoadImage' if total else '✗ 零 = LoadImage 从未被调用！'))
    print('== J diag9 魔数区 (0x800DA718..) 前16字节 ==')
    print('  %s' % rd(0x800DA718, 16).hex())
    print('== K 常驻区尾部 0x800F6D08~0x800F6F00 间隙 ==')
    seg = rd(0x800F6D08, DATA_VA - 0x800F6D08)
    print('  %s' % ('全零 OK' if not any(seg) else '✗ 有数据'))
    print()
    # 在 blob1（第一帧解压结果）里找 CPU 状态痕迹
    print('== L blob第一帧 %d 字节，搜 PC 特征 0x800C0B3C / 队列地址 ==' % len(blob1))
    for pat in (struct.pack('<I', 0x800C0B3C), struct.pack('<I', 0x800F6C60),
                struct.pack('<I', 0x800D5E44)):
        hits = [m for m in range(len(blob1) - 3) if blob1[m:m + 4] == pat][:4]
        print('  %s -> %s' % (pat.hex(), ['%#x' % h for h in hits] or '无'))


if __name__ == '__main__':
    main()
