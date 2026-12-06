#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
57_诊断7_VSync钩子.py —— CPU 直写 GP0 验证（每帧触发，不依赖文字）

为什么换钩点：
  · 上一版挂字库 UV 函数 0x800FB674，它只有 1 个调用者（文本排版函数），
    只在真正画文字时执行；实测状态屏/战斗画面全程 0 次调用。
  · 而且它发生在"绘制之前"，即使写进 VRAM 也会被同一帧的背景整片覆盖。
  · 本版挂 PsyQ 的 VSync 封装（0x800D6744: addiu a0,zero,1 / syscall），
    13 处调用点，每帧必经；我们【在 syscall 之前】画 —— 此时当前帧已画完，
    方块是这一帧最后写进去的东西，不会被覆盖。

地址体系（★实测校准，别再改）：
  · exe 运行时载入在链接地址 0x800C0000（test5_1.sav 中 RAM 0x800C0000 = "SPU:T/O..."）
  · 存档里 RAM 起点 = blob + 0x1A62（不是 +2！前面是 System/CPU 状态块）
    旧脚本用 blob[2:] 读，整体偏 0x1A60，导致"计数器全 0"的假结论
  · 写盘文件偏移 = 0x800 + (VA - 0x800C0000)

代码洞 0x800DA5F8（514 字节，底包全零 + 4 份存档运行时仍全零）

用法：python 57_诊断7_VSync钩子.py [输出目录]   默认 03_洛克人8/成品_诊断7
"""
import os
import shutil
import struct
import sys
from importlib import util as _util

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_诊断7'
EXE_LBA = 23
SEC, USER = 2352, 24
LINK_BASE = 0x800C0000

ENTRY_VA = 0x800D6744       # addiu a0,zero,1 ; syscall
RET_VA = 0x800D674C         # 原 syscall 之后（jr ra）
CAVE_VA = 0x800DA5F8       # 514 字节：镜像零 + 4 份存档运行时仍零
DATA_VA = 0x801E4800

# 0x00 lui   t0,0x801E          3C08801E
# 0x04 ori   t0,t0,0x4800       35084800
# 0x08 lw    t1,0(t0)           8D090000   ; 调用++
# 0x0C addiu t1,t1,1            25290001
# 0x10 sw    t1,0(t0)           AD090000
# 0x14 lui   at,0x1F80          3C011F80
# 0x18 lw    t2,0x1814(at)      8C2A1814   ; GPUSTAT
# 0x1C sw    t2,0x0C(t0)        AD0A000C
# 0x20 sw    ra,0x10(t0)        AD1F0010
# 0x24 sll   t3,t2,5            000A5940   ; bit26 IDLE → bit31
# 0x28 bltz  t3,DRAW            05600006
# 0x2C nop                      00000000
# 0x30 lw    t1,8(t0)           8D090008   ; 超时++
# 0x34 addiu t1,t1,1            25290001
# 0x38 sw    t1,8(t0)           AD090008
# 0x3C j     SKIP               (build 时填真值)
# 0x40 nop                      00000000
# 0x44 lw    t1,4(t0)           8D090004   ; DRAW: 绘制++
# 0x48 addiu t1,t1,1            25290001
# 0x4C sw    t1,4(t0)           AD090004
# 0x50 lui   t1,0x0200          3C090200   ; GP0(02h) 纯红
# 0x54 ori   t1,t1,0x00FF       352900FF
# 0x58 sw    t1,0x1810(at)      AC291810
# 0x5C lui   t1,0x0078          3C090078   ; y=120
# 0x60 ori   t1,t1,0x00A0       352900A0   ; x=160
# 0x64 sw    t1,0x1810(at)      AC291810
# 0x68 lui   t1,0x0020          3C090020   ; h=32
# 0x6C ori   t1,t1,0x0020       35290020   ; w=32
# 0x70 sw    t1,0x1810(at)      AC291810
# 0x74 lui   t1,0x0200          3C090200   ; 第二缓冲
# 0x78 ori   t1,t1,0x00FF       352900FF
# 0x7C sw    t1,0x1810(at)      AC291810
# 0x80 lui   t1,0x0168          3C090168   ; y=360
# 0x84 ori   t1,t1,0x00A0       352900A0   ; x=160
# 0x88 sw    t1,0x1810(at)      AC291810
# 0x8C lui   t1,0x0020          3C090020
# 0x90 ori   t1,t1,0x0020       35290020
# 0x94 sw    t1,0x1810(at)      AC291810
# 0x98 addiu a0,zero,1          24040001   ; SKIP: 重放原指令1
# 0x9C syscall                  0000000C   ;        重放原指令2
# 0xA0 j     0x800D674C         080359D3
# 0xA4 nop                      00000000
CAVE_WORDS = [
    0x3C08801E, 0x35084800, 0x8D090000, 0x25290001,
    0xAD090000, 0x3C011F80, 0x8C2A1814, 0xAD0A000C,
    0xAD1F0010, 0x000A5940, 0x05600006, 0x00000000,
    0x8D090008, 0x25290001, 0xAD090008, 0x00000000,
    0x00000000, 0x8D090004, 0x25290001, 0xAD090004,
    0x3C090200, 0x352900FF, 0xAC291810, 0x3C090078,
    0x352900A0, 0xAC291810, 0x3C090020, 0x35290020,
    0xAC291810, 0x3C090200, 0x352900FF, 0xAC291810,
    0x3C090168, 0x352900A0, 0xAC291810, 0x3C090020,
    0x35290020, 0xAC291810, 0x24040001, 0x0000000C,
    0x080359D3, 0x00000000,
]
IDX_J_SKIP = 0x3C // 4
IDX_J_RET = 0xA0 // 4


def j_word(target):
    return 0x08000000 | ((target >> 2) & 0x03FFFFFF)


def build():
    words = list(CAVE_WORDS)
    words[IDX_J_SKIP] = j_word(CAVE_VA + 0x98)
    words[IDX_J_RET] = j_word(RET_VA)
    cave = struct.pack('<%dI' % len(words), *words)
    entry = struct.pack('<2I', j_word(CAVE_VA), 0x00000000)
    return entry, cave


def verify(cave):
    assert len(cave) == 0xA8, hex(len(cave))
    w = struct.unpack_from('<%dI' % (len(cave) // 4), cave, 0)
    wi = w[0x28 // 4]
    assert (wi >> 26) == 0x01, 'bltz op 应为 1'
    assert ((wi >> 21) & 0x1F) == 11 and ((wi >> 16) & 0x1F) == 0
    assert (0x28 + 4 + (wi & 0xFFFF) * 4) == 0x44
    assert ((w[IDX_J_SKIP] & 0x3FFFFFF) << 2) == ((CAVE_VA + 0x98) & 0xFFFFFFF)
    assert ((w[IDX_J_RET] & 0x3FFFFFF) << 2) == (RET_VA & 0xFFFFFFF)
    print('代码洞自检通过')


def main():
    spec = _util.spec_from_file_location('ps1sector', '99_公共/工具/31_PS1扇区校验.py')
    ps1 = _util.module_from_spec(spec)
    spec.loader.exec_module(ps1)

    entry_off = 0x800 + (ENTRY_VA - LINK_BASE)
    cave_off = 0x800 + (CAVE_VA - LINK_BASE)

    entry, cave = build()
    verify(cave)

    with open(BASE, 'rb') as f:
        def read_at(off, n):
            buf = bytearray()
            while len(buf) < n:
                sec = EXE_LBA + off // 2048
                wi = off % 2048
                take = min(n - len(buf), 2048 - wi)
                f.seek(sec * SEC + USER + wi)
                buf += f.read(take)
                off += take
            return bytes(buf)
        orig = read_at(entry_off, 8)
        orig_cave = read_at(cave_off, 0xA8)
    print('底包入口原指令:', orig.hex())
    assert orig == bytes.fromhex('010004240c000000'), '入口不是 addiu a0,zero,1 / syscall'
    nz = [(i, b) for i, b in enumerate(orig_cave) if b]
    assert not nz, '代码洞非零：%s' % nz[:8]

    os.makedirs(OUT_DIR, exist_ok=True)
    out_t1 = os.path.join(OUT_DIR, 'Rockman 8 (CN) (Track 1).bin')
    shutil.copyfile(BASE, out_t1)

    with open(out_t1, 'r+b') as out:
        edited = set()
        for off, data in ((entry_off, entry), (cave_off, cave)):
            sec = EXE_LBA + off // 2048
            within = USER + off % 2048
            assert within + len(data) <= 2048
            out.seek(sec * SEC + within)
            out.write(data)
            edited.add(sec)
        fixed = 0
        for sec in sorted(edited):
            out.seek(sec * SEC)
            s = bytearray(out.read(SEC))
            if s[15] != 2 or (s[18] & 0x20):
                continue
            ps1.fix_sector(s)
            out.seek(sec * SEC)
            out.write(bytes(s))
            fixed += 1
        print('EDC/ECC 重算 %d 扇区' % fixed)

    with open(out_t1, 'rb') as f:
        def read_exe(off, n):
            buf = bytearray()
            while len(buf) < n:
                sec = EXE_LBA + off // 2048
                wi = off % 2048
                take = min(n - len(buf), 2048 - wi)
                f.seek(sec * SEC + USER + wi)
                buf += f.read(take)
                off += take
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
