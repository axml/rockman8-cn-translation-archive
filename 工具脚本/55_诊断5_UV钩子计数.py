#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
55_诊断5_UV钩子+计数.py —— 验证「CPU 直写 GP0」是否可行（带调用计数）

背景纠错（重要）：
  03_洛克人8/解包工作区/SLPS_006.30 这个文件整体比 CD 内的 exe 错位 0x130 字节
  （拿它的 0x1000 处签名去 CD 里搜，命中 0xed0）。凡是从该文件量出来的 VA 都要 -0x130。
  → 上一版挂在 0x801043C4 的钩子，实际落在某个三角函数/矩阵函数的中段，
     还把入口 2 条指令重放成了别的指令（andi v0,v1,0xff 被替换成 andi a2,a1,...）
     → 这就是用户看到"按 START 闪屏"的原因。
  ★真正的字库 UV 函数（CD exe 反汇编确认）= 0x800FB674
     andi a2,a1,0xff / andi a1,a1,0xff00 / bnez a1,页路径 / sb 0xc(UV) sb 0xd(V)

本版行为：
  钩子 0x800FB674（真 UV 入口）→ 计数 + 记录 GPUSTAT/ra → 等 GPU 的 DMA 空闲(bit27=1)
  → GP0(02h) 在两个缓冲位置各填一个 32x32 红方块 → 重放原 2 条指令 → 跳回 0x800FB67C

数据区（全存档实测 103864 字节全零段 0x801E44A8 起，取 0x801E4800）：
  +0x00 总调用次数
  +0x04 成功执行绘制次数
  +0x08 GPU 忙超时次数
  +0x0C 最后一次 GPUSTAT
  +0x10 最后一次调用者 ra

用法：python 55_诊断5_UV钩子+计数.py [输出目录]   默认 03_洛克人8/成品_诊断5
"""
import os
import shutil
import struct
import sys
from importlib import util as _util

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_诊断5'
EXE_LBA = 23
SEC, USER = 2352, 24

# ★运行时基址：实测 exe 载入在 0x800C1A60（不是 PS-X EXE 头的 t_addr 0x800C0000）
#   实证：test5_1.sav 中 exe 文件偏移 0 处的内容出现在 RAM 0x800C1A60
#   → 本文件所有地址（ENRTY/CAVE/跳转目标）一律用【运行时 VA】
#   → 写盘文件偏移 = 0x800 + (VA - 0x800C1A60)
RT_BASE = 0x800C1A60

ENTRY_VA = 0x800FD0D4       # 真 UV 函数入口（andi a2,a1,0xff），= RT_BASE + 0x3B674
RET_VA = 0x800FD0DC         # 入口 2 条指令之后
CAVE_VA = 0x800DC058        # 514 字节：底包零 + 4 份存档运行时仍零
DATA_VA = 0x801E4800

# 代码洞机器码（顺序即地址顺序，手写，不经汇编器）
#  0x00 lui   t0,0x801E
#  0x04 ori   t0,t0,0x4800
#  0x08 lw    t1,0(t0)          ; 调用计数++
#  0x0C addiu t1,t1,1
#  0x10 sw    t1,0(t0)
#  0x14 lui   at,0x1F80
#  0x18 lw    t2,0x1814(at)     ; GPUSTAT
#  0x1C sw    t2,0x0C(t0)
#  0x20 sw    ra,0x10(t0)       ; 记录调用者
#  0x24 sll   t3,t2,5           ; bit26(IDLE=可接收命令=1) → bit31
#  0x28 bltz  t3,DRAW           ; IDLE=1 → 安全，去画
#  0x2C nop
#  0x30 lw    t1,8(t0)          ; 超时计数++
#  0x34 addiu t1,t1,1
#  0x38 sw    t1,8(t0)
#  0x3C j     SKIP(CAVE+0x98) ; → 跳过绘制
#  0x40 nop
#  0x44 lw    t1,4(t0)          ; DRAW: 绘制计数++
#  0x48 addiu t1,t1,1
#  0x4C sw    t1,4(t0)
#  0x50 lui   t1,0x0200         ; GP0(02h) 填充 颜色=纯红
#  0x54 ori   t1,t1,0x00FF
#  0x58 sw    t1,0x1810(at)
#  0x5C lui   t1,0x0078         ; y=120
#  0x60 ori   t1,t1,0x00A0      ; x=160
#  0x64 sw    t1,0x1810(at)
#  0x68 lui   t1,0x0020         ; h=32
#  0x6C ori   t1,t1,0x0020      ; w=32
#  0x70 sw    t1,0x1810(at)
#  0x74 lui   t1,0x0200         ; 第二个缓冲 (y=360)
#  0x78 ori   t1,t1,0x00FF
#  0x7C sw    t1,0x1810(at)
#  0x80 lui   t1,0x0168         ; y=360
#  0x84 ori   t1,t1,0x00A0      ; x=160
#  0x88 sw    t1,0x1810(at)
#  0x8C lui   t1,0x0020
#  0x90 ori   t1,t1,0x0020
#  0x94 sw    t1,0x1810(at)
#  0x98 andi  a2,a1,0xff        ; SKIP: 重放原指令1
#  0x9C andi  a1,a1,0xff00      ;       重放原指令2
#  0xA0 j     0x800FB67C
#  0xA4 nop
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
    0x35290020, 0xAC291810, 0x30A600FF, 0x30A5FF00,
    0x0803ED9F, 0x00000000,
]

IDX_J_SKIP = 0x3C // 4        # 0x3C 处 j SKIP，目标 CAVE+0x98（build 时填真值）
IDX_J_RET = 0xA0 // 4         # 0xA0 处 j RET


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
    # bltz t3,+6 @0x28 → 0x44
    wi = w[0x28 // 4]
    assert (wi >> 26) == 0x01, 'bltz op 应为 1: %08x' % wi
    assert ((wi >> 21) & 0x1F) == 11 and ((wi >> 16) & 0x1F) == 0, 'bltz rt/rs 错: %08x' % wi
    assert (0x28 + 4 + (wi & 0xFFFF) * 4) == 0x44, hex(wi & 0xFFFF)
    assert ((w[IDX_J_SKIP] & 0x3FFFFFF) << 2) == ((CAVE_VA + 0x98) & 0xFFFFFFF)
    assert ((w[IDX_J_RET] & 0x3FFFFFF) << 2) == (RET_VA & 0xFFFFFFF)
    print('代码洞自检通过（bltz/j 目标全部对齐）')


def main():
    spec = _util.spec_from_file_location('ps1sector', '99_公共/工具/31_PS1扇区校验.py')
    ps1 = _util.module_from_spec(spec)
    spec.loader.exec_module(ps1)

    entry_off = 0x800 + (ENTRY_VA - RT_BASE)
    cave_off = 0x800 + (CAVE_VA - RT_BASE)

    entry, cave = build()
    verify(cave)

    # 先确认底包在该处的原指令是本版假设的两条 andi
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
    assert orig == bytes.fromhex('ff00a63000ffa530'), '入口原指令不是 andi a2,a1,0xff / andi a1,a1,0xff00'
    nz = [(i, b) for i, b in enumerate(orig_cave) if b]
    assert not nz, '代码洞非零：%s' % nz[:8]

    os.makedirs(OUT_DIR, exist_ok=True)
    out_t1 = os.path.join(OUT_DIR, 'Rockman 8 (CN) (Track 1).bin')
    shutil.copyfile(BASE, out_t1)

    patches = [(entry_off, entry), (cave_off, cave)]
    edited = set()
    with open(out_t1, 'r+b') as out:
        for off, data in patches:
            sec = EXE_LBA + off // 2048
            within = USER + off % 2048
            assert within + len(data) <= 2048, '补丁跨扇区'
            out.seek(sec * SEC + within)
            out.write(data)
            edited.add(sec)
        fixed = 0
        for sec in sorted(edited):
            out.seek(sec * SEC)
            s = bytearray(out.read(SEC))
            if s[15] != 2 or (s[18] & 0x20):
                print('  ! 扇区 %d 非 form1' % sec)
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
