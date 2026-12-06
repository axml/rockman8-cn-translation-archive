#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""75_诊断9_字库上传调用者.py —— 抓字库上传那一刻的 ra（调用者返回地址）

已有结论：
  · 0x800D53E4 = PsyQ LoadImage(RECT*, u_long*)，是唯一的 CPU->VRAM 通道
  · 全程调用 170 次；进入关卡不增加；**打开对话时 +1**（7b_1=170 → 7b_2=171）
    ⇒ 那一次就是字库上传（rect 应为 x=0 y=32 w=64 h=224，h=224 会过大块阈值）
  · 诊断8 在"标题/关卡内"两档都是大块=0，符合预期（两次都没开对话）

本诊断要的东西：那一次调用的 **ra**（= 调用 LoadImage 的代码地址）。
有了 ra 就能反汇编文本系统，找到"字库从光盘读进来"的那段代码及其偏移参数，
从而支持 **按场景换字库**（同一页 VRAM、同一套 tpage/UV，只换内容）。

数据区 0x800DA718（exe 代码段，诊断8 已验证魔数不被改写）：
  +0x00 总调用次数
  +0x04 rect.y==32 命中次数
  +0x08 环形写入计数
  +0x0C 魔数 0xDEADBEEF（预填，代码不写）
  +0x10 起 8 条 × 16 字节：rect@0 / rect@4 / src / ra

完全无害：只读 a0/a1/ra 与写自己的数据区，不改游戏状态、不写显存、不读光驱。

用法: python 75_诊断9_字库上传调用者.py [输出目录]
"""
import os
import shutil
import struct
import sys

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_诊断9'
EXE_LBA, SEC, USER = 23, 2352, 24
LINK = 0x800C0000

HOOK_VA, RET_HOOK = 0x800D53E4, 0x800D53EC
CAVE_VA, CAVE_MAX = 0x800DA5F8, 514
CTR = 0x800DA718
MAGIC = 0xDEADBEEF
RING = 8

R = dict(zero=0, at=1, v0=2, v1=3, a0=4, a1=5, a2=6, a3=7,
         t0=8, t1=9, t2=10, t3=11, t4=12, t5=13, t6=14, t7=15,
         s0=16, s1=17, s2=18, s3=19, s4=20, s5=21, s6=22, s7=23,
         t8=24, t9=25, k0=26, k1=27, gp=28, sp=29, fp=30, ra=31)


def reg(x):
    return R[x[1:]] if isinstance(x, str) and x.startswith('$') else int(x)


def enc(mn, *a):
    if mn == 'nop':
        return 0
    if mn == 'lui':
        return (0x0F << 26) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'ori':
        return (0x0D << 26) | (reg(a[1]) << 21) | (reg(a[0]) << 16) | (a[2] & 0xFFFF)
    if mn == 'andi':
        return (0x0C << 26) | (reg(a[1]) << 21) | (reg(a[0]) << 16) | (a[2] & 0xFFFF)
    if mn == 'addiu':
        return (0x09 << 26) | (reg(a[1]) << 21) | (reg(a[0]) << 16) | (a[2] & 0xFFFF)
    if mn == 'addu':
        return (reg(a[1]) << 21) | (reg(a[2]) << 16) | (reg(a[0]) << 11) | 0x21
    if mn == 'lw':
        return (0x23 << 26) | (reg(a[2]) << 21) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'lh':
        return (0x21 << 26) | (reg(a[2]) << 21) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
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
            assert -0x8000 <= args[-1] < 0x8000, '分支 %s 超范围' % lbl
        elif mn in ('j', 'jal'):
            args[0] = labels[args[0]] if isinstance(args[0], str) else args[0]
        out.append(enc(mn, *args))
        addr += 4
    return out, labels


def build():
    items = [
        ('CAVE', 'addiu', '$sp', '$sp', -0x40),
        (None, 'sw', '$s1', 0x24, '$sp'),
        (None, 'lui', '$t0', CTR >> 16),
        (None, 'ori', '$t0', '$t0', CTR & 0xFFFF),
        # --- 总计数 ---
        (None, 'lw', '$t1', 0, '$t0'),
        (None, 'addiu', '$t1', '$t1', 1),
        (None, 'sw', '$t1', 0, '$t0'),
        # --- 环形：12 条 × 16B，idx = (cnt-1) & 7 ---
        (None, 'lw', '$t2', 8, '$t0'),
        (None, 'addiu', '$t2', '$t2', 1),
        (None, 'sw', '$t2', 8, '$t0'),
        (None, 'addiu', '$t2', '$t2', -1),
        (None, 'andi', '$t2', '$t2', RING - 1),
        (None, 'sll', '$t3', '$t2', 4),
        (None, 'addu', '$t3', '$t3', '$t0'),
        (None, 'lw', '$t4', 0, '$a0'),
        (None, 'sw', '$t4', 0x10, '$t3'),
        (None, 'lw', '$t4', 4, '$a0'),
        (None, 'sw', '$t4', 0x14, '$t3'),
        (None, 'sw', '$a1', 0x18, '$t3'),
        (None, 'sw', '$ra', 0x1C, '$t3'),
        # --- y==32 命中计数 ---
        (None, 'lh', '$t5', 2, '$a0'),
        (None, 'addiu', '$t6', '$zero', 32),
        (None, 'bne', '$t5', '$t6', 'TAIL'),
        (None, 'nop',),
        (None, 'lw', '$t5', 4, '$t0'),
        (None, 'addiu', '$t5', '$t5', 1),
        (None, 'sw', '$t5', 4, '$t0'),
        ('TAIL', 'j', RET_HOOK),
        (None, 'nop',),
    ]
    return asm(items, CAVE_VA)


def verify(words, labels):
    import capstone
    assert labels['CAVE'] == CAVE_VA
    need = 0x10 + RING * 16
    assert len(words) * 4 + 0x120 + need - 0x120 <= CAVE_MAX, '代码+数据超出代码洞'
    assert 0x120 + need <= CAVE_MAX, '数据区超出代码洞'
    md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    raw = struct.pack('<%dI' % len(words), *words)
    dis = list(md.disasm(raw, CAVE_VA))
    assert len(dis) == len(words), '反汇编不完整'
    return dis


def main():
    words, labels = build()
    dis = verify(words, labels)
    cave = struct.pack('<%dI' % len(words), *words)
    hook = struct.pack('<2I', enc('j', labels['CAVE']), 0)
    print('代码洞 %d 条 / %d 字节（上限 %d）' % (len(words), len(words) * 4, CAVE_MAX))
    for ins in dis:
        print('  %08x  %-7s %s' % (ins.address, ins.mnemonic, ins.op_str))

    off_hook = 0x800 + (HOOK_VA - LINK)
    off_cave = 0x800 + (CAVE_VA - LINK)
    off_ctr = 0x800 + (CTR - LINK)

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

        assert rd(off_hook, 8) == bytes.fromhex('c0ffbd272400b1af'), '钩点内容不符'
        assert not any(rd(off_cave, CAVE_MAX)), '代码洞不是全零'

        def write_exe(off, data):
            p = 0
            while p < len(data):
                s = EXE_LBA + (off + p) // 2048
                within = USER + (off + p) % 2048
                take = min(len(data) - p, 2048 - (off + p) % 2048)
                out.seek(s * SEC + within)
                out.write(data[p:p + take])
                p += take

        write_exe(off_hook, hook)
        write_exe(off_cave, cave + b'\x00' * (CAVE_MAX - len(cave)))
        write_exe(off_ctr + 0x0C, struct.pack('<I', MAGIC))

        from importlib import util as _util
        spec = _util.spec_from_file_location('ps1sector', '99_公共/工具/31_PS1扇区校验.py')
        ps1 = _util.module_from_spec(spec)
        spec.loader.exec_module(ps1)
        secs = {EXE_LBA + off_hook // 2048, EXE_LBA + off_cave // 2048,
                EXE_LBA + (off_cave + CAVE_MAX - 1) // 2048}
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
        assert rdex(off_hook, 8) == hook
        assert rdex(off_cave, len(cave)) == cave
        assert struct.unpack('<I', rdex(off_ctr + 0x0C, 4))[0] == MAGIC
        print('回读校验通过')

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
    with open(os.path.join(OUT_DIR, 'Rockman 8 (CN).cue'), 'w', encoding='ascii', newline='\r\n') as f:
        f.write(cue)
    print('输出目录: %s' % OUT_DIR)


if __name__ == '__main__':
    main()
