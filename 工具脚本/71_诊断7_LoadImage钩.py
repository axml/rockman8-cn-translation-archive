#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""71_诊断7_LoadImage钩.py —— 钩 GPU 上传函数，抓字库进显存的瞬间

背景：诊断6 的 RAM 盲扫没能给出可信结果（0x801E4900 被游戏当数据用，计数被覆盖）。
但静态逆向找到了真正的关键函数：

  0x800D53E4 = PsyQ libgpu 的 LoadImage(RECT *rect, u_long *src)
      addiu sp,sp,-0x40 / sw s1,0x24(sp) / move s1,a0 / move s2,a1 ...
      lh a0,4(s1)  ← rect->w
      lh a1,6(s1)  ← rect->h
      ... w*h/2 ... sra s0,v0,5   （算 32 位字数）
      lui a0,0xA000                （GP0 0xA0 = CPU->VRAM 上传）
      jal 0x800D6298               （提交）

游戏把自己上传显存的所有贴图都走这里（无论是直接调用还是函数指针派发）。
钩住函数体入口即可拿到：rect(x,y,w,h) 与 src（数据源地址）——
这正是"字库从哪来、什么时候传"的答案，也是后续替换数据源的落点。

做法（无害）：
  · 基底 = 成品_试验0v7（可玩版）
  · 覆盖 0x800D53E4 前 8 字节为 j 代码洞 + nop；洞里重放被覆盖的两条指令
  · 洞里只读 a0/a1 与我们的数据区，不改任何游戏状态、不写显存、不读光盘

数据区（洞内 0x800DA718，exe 代码段，游戏绝不写）：
  +0x00 总调用次数
  +0x04 y==32 且 h>=16 的匹配次数（字库页特征）
  +0x08 第一次匹配 rect(x,y)   +0x0C rect(w,h)   +0x10 src   +0x14 调用序号
  +0x18 src+0   +0x1C src+4   +0x20 src+8   +0x24 src+12
  +0x28 最后一次匹配 rect(x,y) +0x2C rect(w,h)   +0x30 src   +0x34 调用序号
  +0x38 src+0   +0x3C src+4   +0x40 src+8   +0x44 src+12
  +0x48 第一次任意调用 rect(x,y) +0x4C rect(w,h) +0x50 src

用法: python 71_诊断7_LoadImage钩.py [输出目录]
"""
import os
import shutil
import struct
import sys

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_诊断7b'
EXE_LBA, SEC, USER = 23, 2352, 24
LINK = 0x800C0000

HOOK_VA, RET_HOOK = 0x800D53E4, 0x800D53EC     # LoadImage 入口（覆盖前两条指令）
CAVE_VA, CAVE_MAX = 0x800DA5F8, 514
CTR = 0x800DA718                                # 数据区：洞内偏移 0x120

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
    if mn == 'lh':
        return (0x21 << 26) | (reg(a[2]) << 21) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'lhu':
        return (0x25 << 26) | (reg(a[2]) << 21) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'sh':
        return (0x29 << 26) | (reg(a[2]) << 21) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'sll':
        return (reg(a[1]) << 16) | (reg(a[0]) << 11) | ((a[2] & 0x1F) << 6)
    if mn == 'sra':
        return (reg(a[1]) << 16) | (reg(a[0]) << 11) | ((a[2] & 0x1F) << 6) | 0x03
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
            assert -0x8000 <= args[-1] < 0x8000, '分支 %s 超出范围' % lbl
        elif mn in ('j', 'jal'):
            args[0] = labels[args[0]] if isinstance(args[0], str) else args[0]
        out.append(enc(mn, *args))
        addr += 4
    return out, labels


def build():
    items = [
        # ---- 重放被覆盖的两条（CAVE 必须在洞首，否则会跳过重放）----
        ('CAVE', 'addiu', '$sp', '$sp', -0x40),
        (None, 'sw', '$s1', 0x24, '$sp'),
        # ---- 计数 ----
        (None, 'lui', '$t0', CTR >> 16),
        (None, 'ori', '$t0', '$t0', CTR & 0xFFFF),
        (None, 'lw', '$t1', 0, '$t0'),
        (None, 'addiu', '$t1', '$t1', 1),
        (None, 'sw', '$t1', 0, '$t0'),
        # ---- 第一次任意调用：记 rect 与 src ----
        (None, 'addiu', '$t9', '$zero', 1),
        (None, 'bne', '$t1', '$t9', 'SKIP1'),
        (None, 'nop',),
        (None, 'lw', '$t2', 0, '$a0'),
        (None, 'sw', '$t2', 0x48, '$t0'),
        (None, 'lw', '$t2', 4, '$a0'),
        (None, 'sw', '$t2', 0x4C, '$t0'),
        (None, 'sw', '$a1', 0x50, '$t0'),
        # ---- 判字库页：rect->y == 32 且 rect->h >= 16（兼容分块上传）----
        ('SKIP1', 'lh', '$t3', 2, '$a0'),
        (None, 'addiu', '$t4', '$zero', 32),
        (None, 'bne', '$t3', '$t4', 'TAIL'),
        (None, 'nop',),
        (None, 'lh', '$t3', 6, '$a0'),
        (None, 'slti', '$t4', '$t3', 16),
        (None, 'bne', '$t4', '$zero', 'TAIL'),
        (None, 'nop',),
        # ---- 匹配 ----
        (None, 'lw', '$t5', 4, '$t0'),
        (None, 'addiu', '$t6', '$t5', 1),
        (None, 'sw', '$t6', 4, '$t0'),
        (None, 'bne', '$t5', '$zero', 'LAST'),
        (None, 'nop',),
        # 第一次匹配 → +0x08
        (None, 'lw', '$t2', 0, '$a0'),
        (None, 'sw', '$t2', 0x08, '$t0'),
        (None, 'lw', '$t2', 4, '$a0'),
        (None, 'sw', '$t2', 0x0C, '$t0'),
        (None, 'sw', '$a1', 0x10, '$t0'),
        (None, 'sw', '$t1', 0x14, '$t0'),
        (None, 'lw', '$t2', 0, '$a1'),
        (None, 'sw', '$t2', 0x18, '$t0'),
        (None, 'lw', '$t2', 4, '$a1'),
        (None, 'sw', '$t2', 0x1C, '$t0'),
        (None, 'lw', '$t2', 8, '$a1'),
        (None, 'sw', '$t2', 0x20, '$t0'),
        (None, 'lw', '$t2', 12, '$a1'),
        (None, 'sw', '$t2', 0x24, '$t0'),
        # 每次匹配刷新最新一次 → +0x28
        ('LAST', 'lw', '$t2', 0, '$a0'),
        (None, 'sw', '$t2', 0x28, '$t0'),
        (None, 'lw', '$t2', 4, '$a0'),
        (None, 'sw', '$t2', 0x2C, '$t0'),
        (None, 'sw', '$a1', 0x30, '$t0'),
        (None, 'sw', '$t1', 0x34, '$t0'),
        (None, 'lw', '$t2', 0, '$a1'),
        (None, 'sw', '$t2', 0x38, '$t0'),
        (None, 'lw', '$t2', 4, '$a1'),
        (None, 'sw', '$t2', 0x3C, '$t0'),
        (None, 'lw', '$t2', 8, '$a1'),
        (None, 'sw', '$t2', 0x40, '$t0'),
        (None, 'lw', '$t2', 12, '$a1'),
        (None, 'sw', '$t2', 0x44, '$t0'),
        ('TAIL', 'j', RET_HOOK),
        (None, 'nop',),
    ]
    return asm(items, CAVE_VA)


def verify(words, labels):
    import capstone
    assert len(words) * 4 <= 0x120, '代码 %d 字节已越过数据区 +0x120' % (len(words) * 4)
    md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    raw = struct.pack('<%dI' % len(words), *words)
    dis = list(md.disasm(raw, CAVE_VA))
    assert len(dis) == len(words), '有指令未能反汇编 (%d/%d)' % (len(dis), len(words))
    tg = set()
    for i, wd in enumerate(words):
        addr = CAVE_VA + i * 4
        op = wd >> 26
        if op in (0x04, 0x05):
            off = wd & 0xFFFF
            if off >= 0x8000:
                off -= 0x10000
            tg.add(addr + 4 + off * 4)
        elif op in (0x02, 0x03):
            tg.add((addr & 0xF0000000) | ((wd & 0x3FFFFFF) << 2))
    for want in (labels['SKIP1'], labels['LAST'], labels['TAIL'], RET_HOOK):
        assert want in tg, '跳转目标 %08x 未出现' % want
    assert labels['CAVE'] == CAVE_VA, 'CAVE 标签不在洞首: %08x' % labels['CAVE']
    return dis


def main():
    words, labels = build()
    dis = verify(words, labels)
    cave = struct.pack('<%dI' % len(words), *words)
    hook = struct.pack('<2I', enc('j', labels['CAVE']), 0)
    print('代码洞 %d 条 / %d 字节（上限 0x120=288）' % (len(words), len(words) * 4))
    for ins in dis:
        print('  %08x  %-7s %s' % (ins.address, ins.mnemonic, ins.op_str))

    off_hook = 0x800 + (HOOK_VA - LINK)
    off_cave = 0x800 + (CAVE_VA - LINK)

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

        assert rd(off_hook, 8) == bytes.fromhex('c0ffbd272400b1af'), '钩点原字节不符: %s' % rd(off_hook, 8).hex()
        assert not any(rd(off_cave, CAVE_MAX)), '代码洞不是零区'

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

    # 回读校验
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
        assert rdex(off_hook, 8) == hook, '钩子回读不符'
        assert rdex(off_cave, len(cave)) == cave, '代码洞回读不符'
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
    open(os.path.join(OUT_DIR, 'Rockman 8 (CN).cue'), 'w').write(cue)
    print('输出目录:', OUT_DIR)
    print('数据区 %08x' % CTR)


if __name__ == '__main__':
    main()
