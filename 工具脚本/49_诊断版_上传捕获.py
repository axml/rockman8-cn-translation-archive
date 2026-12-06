#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
49_诊断版_上传捕获.py —— 让游戏自己记录"字库上传"的调用者

原理：
  上传辅助函数 0x800D4F58 被所有纹理上传共用（实测开机刷 100+ 次），断点无法筛选。
  改成在 helper 入口跳进 exe 内的一段零填充代码洞，只记录"高度 >= 0xE0 的高块上传"
  （字库 480 行 / 对话框 UI 224 行这类少数），然后照常执行原逻辑、返回。

记录格式（都在 exe 零填充区内，读取时按 RAM 偏移 = VA-0x80000000）：
  0x800F21F0           : u32 计数器（总共发生过多少次"高块上传"）
  0x800F2200 + i*8     : u32 RA（调用者返回地址）
  0x800F2204 + i*8     : u32 wh（高16位=高，低16位=宽，单位 texel/半字）
  i = 0..31（环形，取计数器低5位）

用法： python 49_诊断版_上传捕获.py [输出目录]
       默认输出 03_洛克人8/成品_诊断1/
"""
import os
import shutil
import struct
import sys
from importlib import util as _util

import keystone

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_诊断1'
EXE_LBA = 23                 # SLPS_006.30 在轨 1 的 LBA
SEC, USER = 2352, 24

CODE0 = 0x800C1A60           # 代码基址 VA
CAVE_VA = 0x800DC058         # 零填充洞（exe 文件与运行时均为 0，514 字节）
RET_VA = 0x800D4F64          # 返回原 helper 继续执行的位置（mult v1,v0）
COUNTER_VA = 0x800DC0F0
BUF_VA = 0x800DC100
NSLOT = 32

CAVE_ASM = """    lh    $v1, 4($a1)
    lh    $v0, 6($a1)
    sltiu $t0, $v0, 0x00E0
    bne   $t0, $zero, skip
    nop
    lui   $t1, BASEHI
    lw    $t0, CNTOFF($t1)
    addiu $t2, $t0, 1
    sw    $t2, CNTOFF($t1)
    andi  $t0, $t0, 0x1F
    sll   $t0, $t0, 3
    addu  $t2, $t1, $t0
    sw    $ra, BUFORG($t2)
    sll   $t3, $v0, 16
    andi  $t4, $v1, 0xFFFF
    or    $t3, $t3, $t4
    sw    $t3, BUFORGP4($t2)
skip:
    j     RETPLACEHOLDER
    nop
""".replace('RETPLACEHOLDER', hex(RET_VA))


def asm(code, addr):
    ks = keystone.Ks(keystone.KS_ARCH_MIPS, keystone.KS_MODE_MIPS32 |
                     keystone.KS_MODE_LITTLE_ENDIAN)
    enc, cnt = ks.asm(code, addr)   # keystone: cnt = 成功汇编的语句数
    assert enc, '汇编失败（无输出）'
    return bytes(enc)


def exe_off(code_off):
    """code 偏移 → exe 文件内偏移（exe 头 0x800）"""
    return 0x800 + code_off


def main():
    _spec = _util.spec_from_file_location(
        'ps1sector', '99_公共/工具/31_PS1扇区校验.py')
    ps1 = _util.module_from_spec(_spec)
    _spec.loader.exec_module(ps1)

    entry_off = exe_off(0x134F8)               # VA 0x800D4F58
    cave_off = exe_off(CAVE_VA - CODE0)        # VA 0x800F2040
    entry = asm('j %s\nnop' % hex(CAVE_VA), 0x800D4F58)[:8]   # 只占 8 字节，别碰到后面的 mult
    base_hi = CAVE_VA & 0xFFFF0000
    base_lui = CAVE_VA >> 16
    cave_src = (CAVE_ASM
                .replace('BASEHI', hex(base_lui))
                .replace('CNTOFF', hex(COUNTER_VA - base_hi))
                .replace('BUFORGP4', hex(BUF_VA + 4 - base_hi))
                .replace('BUFORG', hex(BUF_VA - base_hi)))
    cave = asm(cave_src, CAVE_VA)
    print('入口跳转 %d 字节: %s' % (len(entry), entry.hex()))
    print('代码洞   %d 字节 @ %#x  记录区 %#x' % (len(cave), CAVE_VA, BUF_VA))

    os.makedirs(OUT_DIR, exist_ok=True)
    out_t1 = os.path.join(OUT_DIR, 'Rockman 8 (CN) (Track 1).bin')
    print('复制基础镜像（v7 成品）→', out_t1)
    shutil.copyfile(BASE, out_t1)

    patches = [(entry_off, entry), (cave_off, cave)]
    edited = set()
    with open(out_t1, 'r+b') as out:
        for off, data in patches:
            sec = EXE_LBA + off // 2048
            within = USER + off % 2048
            # 跨扇区保护
            assert within + len(data) <= 2048, '补丁跨越扇区边界，需拆分'
            out.seek(sec * SEC + within)
            out.write(data)
            edited.add(sec)
        print('改写扇区:', sorted(edited))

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
        print()
        print('入口读回:', read_exe(entry_off, len(entry)).hex(),
              '一致=', read_exe(entry_off, len(entry)) == entry)
        print('代码洞读回一致=', read_exe(cave_off, len(cave)) == cave)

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
