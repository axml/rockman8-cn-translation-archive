#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
51_诊断版2_上传记录.py —— 记录上传辅助函数的调用者与目标区域

诊断1 的教训：条件写成"高度 >= 0xE0"，结果计数器为 0 ——
但运行时 VRAM 里确实有 v7 的汉字（逐行比对一致），说明字库上传要么分块（每块 h<0xE0），
要么根本不走 0x800D4F58。

helper 参数实证（反汇编 0x800D4F58）：
  a1 -> {u32 xy; u32 wh}   xy=(y<<16)|x，wh=(h<<16)|w（w 单位=16 位字）
  helper 把 xy 写 packet+0x0C、wh 写 packet+0x10

本诊断在 helper 入口跳进代码洞，记录两组：
  A) 前 8 次调用（任意目标）—— 用于确认坐标约定 + 看这个函数到底在传什么
  B) 目标落在字库页区域（x<0x100 且 0x20<=y<0x200）的前 8 次 —— 字库上传
  另有总调用次数

记录布局（RAM 偏移 = VA-0x80000000）：
  0x800DC120  u32 A 计数
  0x800DC124  u32 B 计数
  0x800DC128  u32 总调用次数
  0x800DC130 + i*16 : u32 RA / u32 xy / u32 wh / 0     (A 组)
  0x800DC1B0 + i*16 : u32 RA / u32 xy / u32 wh / 0     (B 组)

用法：python 51_诊断版2_上传记录.py [输出目录]   默认 03_洛克人8/成品_诊断2/
"""
import os
import shutil
import sys
from importlib import util as _util

import keystone

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_诊断2'
EXE_LBA = 23
SEC, USER = 2352, 24

CODE0 = 0x800C1A60
CAVE_VA = 0x800DC058
RET_VA = 0x800D4F64
ACNT_VA = 0x800DC120
BCNT_VA = 0x800DC124
TOTCNT_VA = 0x800DC128
ABUF_VA = 0x800DC130
BBUF_VA = 0x800DC1B0
NSLOT = 8

DBASE_LUI = 0x800E              # lui 基址页


def off_of(va):
    d = va - (DBASE_LUI << 16)
    assert -0x8000 <= d < 0x8000, '偏移超出 16 位范围: %#x' % d
    return d


CAVE_TMPL = """
    lw    $t0, 0($a1)
    lw    $t1, 4($a1)
    lui   $t5, DBASELUI
    lw    $t6, TOTOFF($t5)
    addiu $t6, $t6, 1
    sw    $t6, TOTOFF($t5)
    sltiu $t7, $t6, 9
    beq   $t7, $zero, nofirst
    nop
    lw    $t7, ACNTOFF($t5)
    addiu $t8, $t7, 1
    sw    $t8, ACNTOFF($t5)
    sll   $t7, $t7, 4
    addu  $t7, $t5, $t7
    sw    $ra, ABUFOFF($t7)
    sw    $t0, ABUFOP4($t7)
    sw    $t1, ABUFOP8($t7)
nofirst:
    srl   $t2, $t0, 16
    andi  $t3, $t0, 0xFFFF
    sltiu $t4, $t3, 0x0100
    beq   $t4, $zero, skip
    nop
    sltiu $t4, $t2, 0x0020
    bne   $t4, $zero, skip
    nop
    sltiu $t4, $t2, 0x0200
    beq   $t4, $zero, skip
    nop
    lw    $t6, BCNTOFF($t5)
    sltiu $t7, $t6, NSLOT
    beq   $t7, $zero, skip
    nop
    addiu $t7, $t6, 1
    sw    $t7, BCNTOFF($t5)
    sll   $t6, $t6, 4
    addu  $t7, $t5, $t6
    sw    $ra, BBUFOFF($t7)
    sw    $t0, BBUFOP4($t7)
    sw    $t1, BBUFOP8($t7)
skip:
    lh    $v1, 4($a1)
    lh    $v0, 6($a1)
    j     RETPLACEHOLDER
    nop
"""


def asm(code, addr):
    ks = keystone.Ks(keystone.KS_ARCH_MIPS,
                     keystone.KS_MODE_MIPS32 | keystone.KS_MODE_LITTLE_ENDIAN)
    enc, cnt = ks.asm(code, addr)
    assert enc, '汇编失败（无输出）'
    return bytes(enc)


def build_cave():
    pairs = [
        ('DBASELUI', hex(DBASE_LUI)),
        ('RETPLACEHOLDER', hex(RET_VA)),
        ('NSLOT', str(NSLOT)),
        ('TOTOFF', hex(off_of(TOTCNT_VA))),
        ('ACNTOFF', hex(off_of(ACNT_VA))),
        ('BCNTOFF', hex(off_of(BCNT_VA))),
        ('ABUFOP8', hex(off_of(ABUF_VA + 8))),
        ('ABUFOP4', hex(off_of(ABUF_VA + 4))),
        ('ABUFOFF', hex(off_of(ABUF_VA))),
        ('BBUFOP8', hex(off_of(BBUF_VA + 8))),
        ('BBUFOP4', hex(off_of(BBUF_VA + 4))),
        ('BBUFOFF', hex(off_of(BBUF_VA))),
    ]
    src = CAVE_TMPL
    for k, v in pairs:
        src = src.replace(k, v)
    return asm(src, CAVE_VA)


def main():
    spec = _util.spec_from_file_location('ps1sector', '99_公共/工具/31_PS1扇区校验.py')
    ps1 = _util.module_from_spec(spec)
    spec.loader.exec_module(ps1)

    entry_off = 0x800 + 0x134F8
    cave_off = 0x800 + (CAVE_VA - CODE0)
    entry = asm('j %s\nnop' % hex(CAVE_VA), 0x800D4F58)[:8]
    cave = build_cave()
    print('入口跳转 %d 字节: %s' % (len(entry), entry.hex()))
    print('代码洞   %d 字节 @ %#x' % (len(cave), CAVE_VA))
    assert cave_off + len(cave) < 0x800 + 0x30DE0, '代码洞越界'
    assert CAVE_VA + len(cave) <= ACNT_VA, '代码洞与记录区重叠!'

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
    INDEX 00 00:02:00
    INDEX 01 00:02:00
FILE "Rockman 8 (CN) (Track 3).bin" BINARY
  TRACK 03 AUDIO
    INDEX 00 00:02:00
    INDEX 01 00:02:00
FILE "Rockman 8 (CN) (Track 4).bin" BINARY
  TRACK 04 AUDIO
    INDEX 00 00:02:00
    INDEX 01 00:02:00
'''
    open(os.path.join(OUT_DIR, 'Rockman 8 (CN).cue'), 'w',
         encoding='ascii', newline='\r\n').write(cue)
    print('完成 →', OUT_DIR)


if __name__ == '__main__':
    main()
