#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
54_GP0直写验证.py —— 验证「自己写代码直接操作 GPU」是否可行

背景（静态扫描结论）：
  这个 exe 里
    · 没有一条 sw/sh 写 0x1F801810 (GP0)
    · LoadImage (0x800D86F4) 零引用
    · 两个 0xA0000000 包构建函数 (0x800D6348 / 0x800D4F58) 零引用
    · 诊断版2 实测：0x800D4F58 全程调用次数 = 0
  → 字库上传走的是自定义路径，短期逆不出来；那就绕过它，自己写上传。
    前提是 CPU 直写 GP0 在本作可行 —— 本工具就是验证这个前提。

本版行为：
  UV 函数入口 (0x801043C4) 挂钩 → 等 GPU 的 DMA 空闲 → GP0(02h) 在 (160,120)
  填一个 32x32 红方块 → 执行被覆盖的 2 条原指令 → 跳回。

判定：
  ★ 出现红方块、画面正常 → 通路成立，自建字库上传可做
  ★ 出现红方块但画面花屏 → 通路成立、时机需改（插到了 DMA 流中间）
  ★ 没有红方块           → CPU 直写被拦，改走 DMA 链

注意：全部指令用机器码直接写，不经汇编器 —— 实测 keystone 会自动补延迟槽，
      导致后续指令地址整体后移、分支目标全错。

用法：python 54_GP0直写验证.py [输出目录]   默认 03_洛克人8/成品_诊断3/
"""
import os
import shutil
import struct
import sys
from importlib import util as _util

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_诊断3'
EXE_LBA = 23
SEC, USER = 2352, 24

ENTRY_VA = 0x801043C4       # UV 函数入口（andi a2,a1,0xff）
RET_VA = 0x801043CC         # 入口 2 条指令之后
CAVE_VA = 0x800DC058

# 代码洞机器码（顺序即地址顺序）
#  0x00 lui   at,0x1F80
#  0x04 lui   t2,0x0001          ; 超时计数
#  0x08 lw    t1,0x1814(at)      ; GPUSTAT              <- WAIT
#  0x0C nop
#  0x10 sll   t1,t1,4            ; bit27(DMA 空闲=1) 移到 bit31
#  0x14 bltz  t1,+6              ; 空闲 → DRAW
#  0x18 nop                      ; (延迟槽)
#  0x1C addiu t2,t2,-1           ; 未空闲：倒数
#  0x20 bne   t2,zero,-7         ; 未超时 → WAIT
#  0x24 nop                      ; (延迟槽)
#  0x28 j     SKIP               ; 超时放弃，只执行原指令
#  0x2C nop
#  0x30 lui   t0,0x0200          ; GP0(02h) 填充矩形     <- DRAW
#  0x34 ori   t0,t0,0x00FF       ; 颜色 纯红 (R=FF)
#  0x38 sw    t0,0x1810(at)
#  0x3C lui   t0,0x0078          ; y = 120
#  0x40 ori   t0,t0,0x00A0       ; x = 160
#  0x44 sw    t0,0x1810(at)
#  0x48 lui   t0,0x0020          ; h = 32
#  0x4C ori   t0,t0,0x0020       ; w = 32
#  0x50 sw    t0,0x1810(at)
#  0x54 andi  a2,a1,0xff         ; 原指令 1              <- SKIP
#  0x58 andi  a1,a1,0xff00       ; 原指令 2
#  0x5C j     RET
#  0x60 nop
#
# ★GPUSTAT 语义（psx-spx）：bit24~26 = 就绪标志(1=就绪)，bit27 = DMA 空闲(1=空闲)。
#   上一版错误：等 bit26==0（=不就绪才画，逻辑正好反了），且 beqz 整字判断
#   把 bit21~31 全绑进条件 → 实机永不触发。本版只测 bit27。
CAVE_WORDS = [
    0x3C011F80, 0x3C0A0001, 0x8C291814, 0x00000000,
    0x00094900, 0x05200006, 0x00000000, 0x214AFFFF,
    0x1540FFF9, 0x00000000, 0x0803702B, 0x00000000,
    0x3C080200, 0x350800FF, 0xAC281810, 0x3C080078,
    0x350800A0, 0xAC281810, 0x3C080020, 0x35080020,
    0xAC281810, 0x30A600FF, 0x30A5FF00, 0x080410F3,
    0x00000000,
]

J_SKIP = 0x28 // 4
J_RET = 0x5C // 4


def j_word(target):
    """j 指令：低 26 位 = 目标地址 >> 2"""
    return 0x08000000 | ((target >> 2) & 0x03FFFFFF)


def build():
    words = list(CAVE_WORDS)
    words[J_SKIP] = j_word(CAVE_VA + 0x54)
    words[J_RET] = j_word(RET_VA)
    cave = struct.pack('<%dI' % len(words), *words)
    entry = struct.pack('<2I', j_word(CAVE_VA), 0x00000000)
    return entry, cave


def verify(cave):
    assert len(cave) == 0x64, len(cave)
    w = struct.unpack_from('<%dI' % (len(cave) // 4), cave, 0)
    # bltz t1,+6 @0x14 → 目标 0x30 （REGIMM op=1: 0x05200006）
    wi = w[0x14 // 4]
    assert (wi >> 26) == 0x01 and ((wi >> 21) & 0x1F) == 9 and ((wi >> 16) & 0x1F) == 0, 'bltz 编码错: %08x' % wi
    off = w[0x14 // 4] & 0xFFFF
    assert off < 0x8000 and (0x14 + 4 + off * 4) == 0x30, hex(off)
    # bne t2,-7 @0x20 → 目标 0x08 (WAIT)
    assert (w[0x20 // 4] >> 26) == 0x05, 'bne 编码错'
    off = w[0x20 // 4] & 0xFFFF
    if off >= 0x8000:
        off -= 0x10000
    assert (0x20 + 4 + off * 4) == 0x08, off
    assert ((w[J_SKIP] & 0x03FFFFFF) << 2) == ((CAVE_VA + 0x54) & 0x0FFFFFFF)
    assert ((w[J_RET] & 0x03FFFFFF) << 2) == (RET_VA & 0x0FFFFFFF)
    print('分支目标自检通过')


def main():
    spec = _util.spec_from_file_location('ps1sector', '99_公共/工具/31_PS1扇区校验.py')
    ps1 = _util.module_from_spec(spec)
    spec.loader.exec_module(ps1)

    entry_off = 0x800 + (ENTRY_VA - 0x800C0000)
    cave_off = 0x800 + (CAVE_VA - 0x800C0000)

    entry, cave = build()
    verify(cave)
    print('入口跳转 %d 字节: %s' % (len(entry), entry.hex()))
    print('代码洞   %d 字节 @ %#x' % (len(cave), CAVE_VA))

    os.makedirs(OUT_DIR, exist_ok=True)
    out_t1 = os.path.join(OUT_DIR, 'Rockman 8 (CN) (Track 1).bin')
    shutil.copyfile(BASE, out_t1)

    patches = [(entry_off, entry), (cave_off, cave)]
    edited = set()
    with open(out_t1, 'r+b') as out:
        for off, data in patches:
            sec = EXE_LBA + off // 2048
            within = USER + off % 2048
            assert within + len(data) <= 2048, '补丁跨扇区，需拆分'
            out.seek(sec * SEC + within)
            out.write(data)
            edited.add(sec)
        fixed = 0
        for sec in sorted(edited):
            out.seek(sec * SEC)
            s = bytearray(out.read(SEC))
            if s[15] != 2 or (s[18] & 0x20):
                print('  ! 扇区 %d 非 form1，跳过' % sec)
                continue
            ps1.fix_sector(s)
            out.seek(sec * SEC)
            out.write(bytes(s))
            fixed += 1
        print('EDC/ECC 重算 %d 扇区' % fixed)

    with open(out_t1, 'rb') as f:
        def read_exe(off, n):
            buf = bytearray()
            while n > 0:
                sec = EXE_LBA + off // 2048
                within = off % 2048
                take = min(n, 2048 - within)
                f.seek(sec * SEC + USER + within)
                buf += f.read(take)
                off += take
                n -= take
            return bytes(buf)
        print('入口读回一致 =', read_exe(entry_off, len(entry)) == entry)
        print('代码洞读回一致 =', read_exe(cave_off, len(cave)) == cave)

    for i, t in enumerate(['Rockman 8 - Metal Heroes (Japan) (Track 2).bin',
                           'Rockman 8 - Metal Heroes (Japan) (Track 3).bin',
                           'Rockman 8 - Metal Heroes (Japan) (Track 4).bin'], start=2):
        shutil.copyfile('03_洛克人8/原版/' + t,
                        os.path.join(OUT_DIR, 'Rockman 8 (CN) (Track %d).bin' % i))
    cue = '''FILE "Rockman 8 (CN) (Track 1).bin" BINARY
  TRACK 01 MODE2/2352
    INDEX 01 00:00:00

FILE "Rockman 8 (CN) (Track 2).bin" BINARY
  TRACK 02 AUDIO
    INDEX 01 00:00:00

FILE "Rockman 8 (CN) (Track 3).bin" BINARY
  TRACK 03 AUDIO
    INDEX 01 00:00:00

FILE "Rockman 8 (CN) (Track 4).bin" BINARY
  TRACK 04 AUDIO
    INDEX 01 00:00:00
'''
    open(os.path.join(OUT_DIR, 'Rockman 8 (CN).cue'), 'w').write(cue)
    print('输出目录:', OUT_DIR)


if __name__ == '__main__':
    main()
