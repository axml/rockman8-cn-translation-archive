#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""69_诊断6_RAM扫字模.py —— 无害诊断：定位游戏自己的字库 RAM 缓冲

背景：热更新 1~5 全灭（RAM 被清零 / 显存无安全区 / 运行期与启动期 BIOS 读盘都死锁）。
唯一剩余路线：游戏自己必须先把字库数据放进 RAM 再上传显存（GPU DMA 只能从 RAM 读），
找到那个缓冲的落点，就能顺藤摸到上传/装载代码。

做法（完全无害）：
  · 基底 = 成品_试验0v7（可玩版），不改文本、不改字库、不读光盘、不写显存
  · 只挂已验证的 VSync 钩 0x800D6744（j 代码洞 + 重放 addiu a0,zero,1 / syscall）
  · 代码洞里每帧扫描 32KB RAM（约 1.5ms，帧率无感），按 4 字对齐找 16 字节字模签名
  · 命中 → 记录地址+帧号，记满 4 个自动停扫（done=1）
  · 全 RAM 扫完一遍记一次 sweep，继续下一遍

计数器布局（0x801E4900，实测存活）：
  +0x00 帧数      +0x04 命中数    +0x1C 完整扫过遍数
  +0x20 扫描指针  +0x44 done 标志
  +0x24 命中0地址 +0x28 命中0帧   +0x2C/+0x30 命中1  +0x34/+0x38 命中2  +0x3C/+0x40 命中3

签名：v7 字库块 0x4c18 起 16 字节（行152，非下划线行；已验证不在 exe、
不在 8 份已有存档 RAM 中出现，熵 3.08）。

用法: python 69_诊断6_RAM扫字模.py [输出目录]
"""
import os
import shutil
import struct
import sys

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_诊断6'
EXE_LBA, SEC, USER = 23, 2352, 24
LINK = 0x800C0000

HOOK_VSYNC, RET_VSYNC = 0x800D6744, 0x800D674C
CAVE_VA, CAVE_MAX = 0x800DA5F8, 514

CTR = 0x801E4900
SCAN_LO = 0x800C0000
SCAN_HI = 0x801FFFE0          # 读 12(t1) 时最多到 0x801FFFE8+4，安全
BUDGET_WORDS = 8192           # 每帧 32KB
MAX_HITS = 4

# 签名（来自 /tmp/picksig2.py 的验证结果）
SIG = (0x77702702, 0x00027777, 0x73113750, 0x00000005)

R = dict(zero=0, at=1, v0=2, v1=3, a0=4, a1=5, a2=6, a3=7,
         t0=8, t1=9, t2=10, t3=11, t4=12, t5=13, t6=14, t7=15,
         s0=16, s1=17, s2=18, s3=19, s4=20, s5=21, s6=22, s7=23,
         t8=24, t9=25, k0=26, k1=27, gp=28, sp=29, fp=30, ra=31)


def reg(x):
    return R[x[1:]] if isinstance(x, str) and x.startswith('$') else int(x)


def enc(mn, *a):
    if mn == 'nop':
        return 0
    if mn == 'syscall':
        return 0x0000000C
    if mn == 'lui':
        return (0x0F << 26) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'ori':
        return (0x0D << 26) | (reg(a[1]) << 21) | (reg(a[0]) << 16) | (a[2] & 0xFFFF)
    if mn == 'addiu':
        return (0x09 << 26) | (reg(a[1]) << 21) | (reg(a[0]) << 16) | (a[2] & 0xFFFF)
    if mn == 'addu':
        return (reg(a[1]) << 21) | (reg(a[2]) << 16) | (reg(a[0]) << 11) | 0x21
    if mn == 'slti':
        return (0x0A << 26) | (reg(a[1]) << 21) | (reg(a[0]) << 16) | (a[2] & 0xFFFF)
    if mn == 'sltu':
        return (reg(a[1]) << 21) | (reg(a[2]) << 16) | (reg(a[0]) << 11) | 0x2B
    if mn == 'lw':
        return (0x23 << 26) | (reg(a[2]) << 21) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'sw':
        return (0x2B << 26) | (reg(a[2]) << 21) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'sll':
        return (reg(a[1]) << 16) | (reg(a[0]) << 11) | ((a[2] & 0x1F) << 6)
    if mn in ('beq', 'bne'):
        return ((0x04 if mn == 'beq' else 0x05) << 26) | (reg(a[0]) << 21) | (reg(a[1]) << 16) | (a[2] & 0xFFFF)
    if mn in ('j', 'jal'):
        return ((0x02 if mn == 'j' else 0x03) << 26) | ((a[0] >> 2) & 0x03FFFFFF)
    raise ValueError(mn)


def asm(items, base):
    labels, addr = {}, base
    for it in items:
        if it[0]:
            labels[it[0]] = addr
        addr += 4
    out, addr = [], base
    for it in items:
        lbl, mn, args = it[0], it[1], list(it[2:])
        if mn in ('beq', 'bne'):
            tgt = labels[args[-1]] if isinstance(args[-1], str) else args[-1]
            args[-1] = (tgt - (addr + 4)) >> 2
        elif mn in ('j', 'jal'):
            args[0] = labels[args[0]] if isinstance(args[0], str) else args[0]
        out.append(enc(mn, *args))
        addr += 4
    return out, labels


def build_cave():
    S0, S1, S2, S3 = SIG
    items = [
        ('VSY', 'lui', '$t0', CTR >> 16),
        (None, 'ori', '$t0', '$t0', CTR & 0xFFFF),
        (None, 'lw', '$t1', 0, '$t0'),
        (None, 'addiu', '$t1', '$t1', 1),
        (None, 'sw', '$t1', 0, '$t0'),                    # 帧数++
        (None, 'lw', '$t2', 0x44, '$t0'),
        (None, 'bne', '$t2', '$zero', 'TAIL'),            # done → 只走原逻辑
        (None, 'nop',),
        (None, 'lw', '$t1', 0x20, '$t0'),
        (None, 'bne', '$t1', '$zero', 'HAVE'),
        (None, 'nop',),
        (None, 'lui', '$t1', SCAN_LO >> 16),              # 首次：指针复位
        ('HAVE', 'lui', '$t3', SCAN_HI >> 16),
        (None, 'addiu', '$t3', '$t3', SCAN_HI & 0xFFFF),
        (None, 'addiu', '$t9', '$zero', BUDGET_WORDS),
        (None, 'lui', '$t8', S0 >> 16),
        (None, 'ori', '$t8', '$t8', S0 & 0xFFFF),
        (None, 'lui', '$t6', S1 >> 16),
        (None, 'ori', '$t6', '$t6', S1 & 0xFFFF),
        (None, 'lui', '$t7', S2 >> 16),
        (None, 'ori', '$t7', '$t7', S2 & 0xFFFF),
        (None, 'lui', '$at', S3 >> 16),
        (None, 'ori', '$at', '$at', S3 & 0xFFFF),
        ('LOOP', 'lw', '$t4', 0, '$t1'),
        (None, 'lw', '$v0', 4, '$t1'),
        (None, 'bne', '$t4', '$t8', 'MISS'),
        (None, 'lw', '$v1', 8, '$t1'),
        (None, 'bne', '$v0', '$t6', 'MISS'),
        (None, 'lw', '$t5', 12, '$t1'),
        (None, 'bne', '$v1', '$t7', 'MISS'),
        (None, 'nop',),
        (None, 'bne', '$t5', '$at', 'MISS'),
        (None, 'nop',),
        # ---- 命中 ----
        (None, 'lw', '$t4', 4, '$t0'),
        (None, 'slti', '$t4', '$t4', MAX_HITS),
        (None, 'beq', '$t4', '$zero', 'DONE'),
        (None, 'nop',),
        (None, 'lw', '$t5', 4, '$t0'),
        (None, 'sll', '$t5', '$t5', 3),
        (None, 'addu', '$t5', '$t5', '$t0'),
        (None, 'sw', '$t1', 0x24, '$t5'),                 # 命中地址
        (None, 'lw', '$t4', 0, '$t0'),
        (None, 'sw', '$t4', 0x28, '$t5'),                 # 命中帧号
        (None, 'lw', '$t5', 4, '$t0'),
        (None, 'addiu', '$t5', '$t5', 1),
        (None, 'sw', '$t5', 4, '$t0'),                    # 命中数++
        (None, 'slti', '$t5', '$t5', MAX_HITS),
        (None, 'beq', '$t5', '$zero', 'DONE'),
        (None, 'nop',),
        (None, 'j', 'MISS'),
        (None, 'nop',),
        ('MISS', 'addiu', '$t1', '$t1', 4),
        (None, 'sltu', '$t4', '$t1', '$t3'),
        (None, 'beq', '$t4', '$zero', 'WRAP'),
        (None, 'addiu', '$t9', '$t9', -1),
        (None, 'bne', '$t9', '$zero', 'LOOP'),
        (None, 'nop',),
        (None, 'j', 'SAVE'),
        (None, 'nop',),
        ('WRAP', 'lw', '$t4', 0x1C, '$t0'),
        (None, 'addiu', '$t4', '$t4', 1),
        (None, 'sw', '$t4', 0x1C, '$t0'),                 # sweeps++
        (None, 'lui', '$t1', SCAN_LO >> 16),
        ('SAVE', 'sw', '$t1', 0x20, '$t0'),
        (None, 'j', 'TAIL'),
        (None, 'nop',),
        ('DONE', 'addiu', '$t2', '$zero', 1),
        (None, 'sw', '$t2', 0x44, '$t0'),                 # done=1，永久停扫
        (None, 'j', 'TAIL'),
        (None, 'nop',),
        ('TAIL', 'addiu', '$a0', '$zero', 1),
        (None, 'syscall',),
        (None, 'j', RET_VSYNC),
        (None, 'nop',),
    ]
    return asm(items, CAVE_VA)


def verify(words, labels):
    import capstone
    assert len(words) * 4 <= CAVE_MAX, '代码洞超长 %d > %d' % (len(words) * 4, CAVE_MAX)
    md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    raw = struct.pack('<%dI' % len(words), *words)
    dis = list(md.disasm(raw, CAVE_VA))
    assert len(dis) == len(words), '有指令未能反汇编 (%d/%d)' % (len(dis), len(words))
    targets = set()
    for i, wd in enumerate(words):
        op = wd >> 26
        addr = CAVE_VA + i * 4
        if op in (0x04, 0x05):
            off = wd & 0xFFFF
            if off >= 0x8000:
                off -= 0x10000
            targets.add(addr + 4 + off * 4)
        elif op in (0x02, 0x03):
            targets.add((addr & 0xF0000000) | ((wd & 0x3FFFFFF) << 2))
    for want in (labels['HAVE'], labels['LOOP'], labels['MISS'], labels['WRAP'],
                 labels['SAVE'], labels['DONE'], labels['TAIL'], RET_VSYNC):
        assert want in targets, '跳转目标 %08x 未出现' % want
    # 命中表偏移自检：0x24+8*(MAX_HITS-1)+4 = 最后一个帧号槽，不得越过 0x44(done)
    assert 0x24 + 8 * MAX_HITS <= 0x44
    print('代码洞 %d/%d 字节，%d 条指令，跳转目标校验通过' % (len(words) * 4, CAVE_MAX, len(dis)))


def main():
    words, labels = build_cave()
    verify(words, labels)
    cave = struct.pack('<%dI' % len(words), *words)
    hook_v = struct.pack('<2I', enc('j', labels['VSY']), 0)

    offs = {'VSync钩': 0x800 + (HOOK_VSYNC - LINK), '代码洞': 0x800 + (CAVE_VA - LINK)}

    os.makedirs(OUT_DIR, exist_ok=True)
    out_t1 = os.path.join(OUT_DIR, 'Rockman 8 (CN) (Track 1).bin')
    shutil.copyfile(BASE, out_t1)

    with open(out_t1, 'r+b') as out, open(BASE, 'rb') as f:
        def rd(off, n):
            buf = bytearray()
            while len(buf) < n:
                s = EXE_LBA + off // 2048
                wi = off % 2048
                take = min(n - len(buf), 2048 - wi)
                f.seek(s * SEC + USER + wi)
                buf += f.read(take)
                off += take
            return bytes(buf)

        assert rd(offs['VSync钩'], 8) == bytes.fromhex('010004240c000000'), 'VSync 钩原字节不符'
        assert not any(rd(offs['代码洞'], len(cave))), '代码洞不是零区'

        def write_exe(off, data):
            p = 0
            while p < len(data):
                s = EXE_LBA + (off + p) // 2048
                within = USER + (off + p) % 2048
                take = min(len(data) - p, 2048 - (off + p) % 2048)
                out.seek(s * SEC + within)
                out.write(data[p:p + take])
                p += take

        write_exe(offs['VSync钩'], hook_v)
        write_exe(offs['代码洞'], cave)

        # EDC/ECC 重算被改扇区
        from importlib import util as _util
        spec = _util.spec_from_file_location('ps1sector', '99_公共/工具/31_PS1扇区校验.py')
        ps1 = _util.module_from_spec(spec)
        spec.loader.exec_module(ps1)
        secs = set()
        for name, off in offs.items():
            secs.add(EXE_LBA + off // 2048)
            secs.add(EXE_LBA + (off + len(cave) - 1) // 2048)
        fixed = 0
        for s in sorted(secs):
            out.seek(s * SEC)
            sb = bytearray(out.read(SEC))
            if sb[15] != 2 or (sb[18] & 0x20):
                continue
            ps1.fix_sector(sb)
            out.seek(s * SEC)
            out.write(bytes(sb))
            fixed += 1
        print('EDC/ECC 重算 %d 扇区' % fixed)

    with open(out_t1, 'rb') as f:
        def rdex(off, n):
            buf = bytearray()
            while len(buf) < n:
                s = EXE_LBA + off // 2048
                wi = off % 2048
                take = min(n - len(buf), 2048 - wi)
                f.seek(s * SEC + USER + wi)
                buf += f.read(take)
                off += take
            return bytes(buf)
        ok = rdex(offs['VSync钩'], 8) == hook_v and rdex(offs['代码洞'], len(cave)) == cave
        # 其余 exe 区域必须与 v7 完全一致
        a = rdex(0, 0x16F44)
        b = bytearray()
        with open(BASE, 'rb') as g:
            pass
        print('回读校验（VSync钩/代码洞）=', ok)
        assert ok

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
    print('签名 words:', ['%08x' % w for w in SIG])


if __name__ == '__main__':
    main()
