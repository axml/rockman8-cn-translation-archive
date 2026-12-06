#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""77_动态字格POC.py —— 验证"安全区常驻字模 + 派发器补传显存"全链路

背景（2026-11-04 突破）：
  · 游戏有 64 项 GPU 任务队列 @0x800F5430（每项 96B，内嵌 rect+src），
    派发器在 0x800D5DC0 一带，jalr 调用 LoadImage(0x800D53E4) 等函数，
    jalr 返回点 = 0x800D5E44（诊断9 的 ra 实证）
  · 全存档比对：0x800F6C54~0x800F74C4 在 8 份存档（标题/关卡/对话/菜单）中从未被写过
  · crt0 BSS 清零循环：0x800C0B3C 起，终点常数 0x75b0 在 0x800C0B48
    （exe 头 b_addr=0 ⇒ BIOS 不清 BSS，只有这条循环清）

本镜像做三件事：
  1. BSS 清零终点 0x75b0 → 0x6c54：把尾部 ~2KB 划出 BSS，游戏永不覆盖
     （注：0x800C0B90 的第二个 0x75b0 是 InitHeap 堆起始 0x800F75B0，
       位于常驻区上方、堆向上生长 ⇒ 不冲突，不改）
  2. 常驻区 0x800F6C60 放代码 + 6 个测试字模（0x800F6F00 起，768B）
  3. 派发器 jalr 返回点 0x800D5E44 换成 j 常驻区：
     先等 DMA 通道2（D2_CHCR 0x1F8010A8 bit24）清零 —— LoadImage 收尾会
     启动 GPU DMA 后立即返回（0x800D55C0~0x800D5608 实证），此时 DMA 在飞，
     CPU 直写 GP0 会混进 DMA 流 = v_1 黑屏根因；
     再等 GPUSTAT bit26，然后用 GP0(0xA0) 直写把 6 个字模补传到显存字库页
     CA~CF 格（rect (40..60,224,4,16)；GPU FIFO 顺序保证我们后写后生效）
  4. v7 文本里 装(0xCA)/谢(0xCB)/追(0xCC)/透(0xCD)/铲(0xCE)/间(0xCF)
     本来就在用这些格 ⇒ 链路通的表现：这六个字全部变成实心方块

无害性：不改文本、不读光盘、不碰解析器；补传只写 CA~CF 六个空白背景格。

用法: python 77_动态字格POC.py [输出目录]
"""
import os
import shutil
import struct
import sys

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_动态字格POC2'
EXE_LBA, SEC, USER = 23, 2352, 24
LINK = 0x800C0000

# ---- 关键地址 ----
BSS_END_VA = 0x800C0B48        # addiu v1,v1,0x75b0 —— 改成立即数 0x6c54
DISP_VA = 0x800D5E44           # jalr 返回点（lui v1 / lw v1，8 字节）
CAVE_VA = 0x800F6C60           # 常驻区代码起点
DATA_VA = 0x800F6F00           # 字模数据起点（768B）
CAVE_LIMIT = 0x800F74C0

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
    if mn == 'addiu':
        return (0x09 << 26) | (reg(a[1]) << 21) | (reg(a[0]) << 16) | (a[2] & 0xFFFF)
    if mn == 'addu':
        return (reg(a[1]) << 21) | (reg(a[2]) << 16) | (reg(a[0]) << 11) | 0x21
    if mn == 'or':
        return (reg(a[1]) << 21) | (reg(a[2]) << 16) | (reg(a[0]) << 11) | 0x25
    if mn == 'lw':
        return (0x23 << 26) | (reg(a[2]) << 21) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'sw':
        return (0x2B << 26) | (reg(a[2]) << 21) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'sll':
        return (reg(a[1]) << 16) | (reg(a[0]) << 11) | ((a[2] & 0x1F) << 6)
    if mn == 'bltz':
        return (1 << 26) | (reg(a[0]) << 21) | (a[1] & 0xFFFF)
    if mn == 'bgez':
        return (1 << 26) | (reg(a[0]) << 21) | (1 << 16) | (a[1] & 0xFFFF)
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
        if mn in ('beq', 'bne', 'bltz', 'bgez'):
            tgt = labels[args[-1]] if isinstance(args[-1], str) else args[-1]
            args[-1] = (tgt - (addr + 4)) >> 2
            assert -0x8000 <= args[-1] < 0x8000, '分支 %s 超范围' % lbl
        elif mn in ('j', 'jal'):
            args[0] = labels[args[0]] if isinstance(args[0], str) else args[0]
        out.append(enc(mn, *args))
        addr += 4
    return out, labels


def build_disp():
    """派发器补传：先等 GPU DMA 通道2 空闲，再等 GPUSTAT，然后把 6 个字模传到 CA~CF 格"""
    items = [
        ('DISP', 'lui', '$t0', 0x1F80),
        (None, 'ori', '$t0', '$t0', 0x10A8),      # D2_CHCR (GPU DMA 通道2)
        ('DW', 'lw', '$t7', 0, '$t0'),
        (None, 'nop',),
        (None, 'sll', '$t7', '$t7', 7),           # bit24 → bit31
        (None, 'bltz', '$t7', 'DW'),              # bit24=1 → DMA 在飞 → 等
        (None, 'nop',),
        (None, 'lui', '$t0', 0x1F80),
        (None, 'ori', '$t0', '$t0', 0x1814),      # GPUSTAT
        (None, 'addiu', '$t1', '$t0', -4),        # GP0
        (None, 'lui', '$t2', DATA_VA >> 16),
        (None, 'ori', '$t2', '$t2', DATA_VA & 0xFFFF),
        (None, 'lui', '$t3', 0xA000),             # GP0 A0 命令字
        (None, 'addiu', '$t4', '$zero', 40),      # x = 40 (cell CA)
        (None, 'addiu', '$t5', '$zero', 224),     # y = 224
        (None, 'addiu', '$t6', '$zero', 6),       # 6 格
        ('LOOP',),
        ('W1', 'lw', '$t7', 0, '$t0'),
        (None, 'nop',),
        (None, 'sll', '$t7', '$t7', 5),
        (None, 'bgez', '$t7', 'W1'),              # bit26=0 → 忙 → 等
        (None, 'nop',),
        (None, 'sw', '$t3', 0, '$t1'),            # 0xA0000000
        (None, 'sll', '$t7', '$t5', 16),
        (None, 'or', '$t7', '$t7', '$t4'),        # (y<<16)|x
        (None, 'sw', '$t7', 0, '$t1'),
        (None, 'lui', '$t7', 0x0010),
        (None, 'ori', '$t7', '$t7', 4),           # (h<<16)|w = 16x4
        (None, 'sw', '$t7', 0, '$t1'),
        (None, 'addiu', '$t7', '$zero', 32),      # 32 字数据
        ('IL', 'lw', '$t8', 0, '$t2'),
        (None, 'addiu', '$t2', '$t2', 4),
        (None, 'sw', '$t8', 0, '$t1'),
        (None, 'bne', '$t7', '$zero', 'IL'),
        (None, 'addiu', '$t7', '$t7', -1),
        (None, 'addiu', '$t4', '$t4', 4),
        (None, 'bne', '$t6', '$zero', 'LOOP'),
        (None, 'addiu', '$t6', '$t6', -1),
        # ---- 重放被覆盖的两条，回派发器 ----
        (None, 'lui', '$v1', 0x800E),
        (None, 'lw', '$v1', -0x4EB4, '$v1'),
        (None, 'j', 0x800D5E4C),
        (None, 'nop',),
    ]
    items = [it if len(it) > 1 else (it[0], 'nop') for it in items]
    return asm(items, CAVE_VA)


def make_glyphs():
    """6 个实心方块（nib7 主体色，12x12，与 v7 字形同色系）"""
    row = bytes([0x00, 0x77, 0x77, 0x77, 0x77, 0x77, 0x77, 0x00])
    glyph = b''.join(row if 2 <= r <= 13 else b'\x00' * 8 for r in range(16))
    assert len(glyph) == 128
    return glyph * 6


def verify(words, labels):
    import capstone
    assert labels['DISP'] == CAVE_VA
    end = CAVE_VA + len(words) * 4
    assert end <= DATA_VA, '代码 0x%X 越过数据区' % end
    assert DATA_VA + 768 <= CAVE_LIMIT
    md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    raw = struct.pack('<%dI' % len(words), *words)
    dis = list(md.disasm(raw, CAVE_VA))
    assert len(dis) == len(words), '反汇编不完整 %d/%d' % (len(dis), len(words))
    return dis


def main():
    words, labels = build_disp()
    dis = verify(words, labels)
    cave = struct.pack('<%dI' % len(words), *words)
    glyphs = make_glyphs()
    print('常驻区代码 %d 条 / %d 字节（0x%08x ~ 0x%08x）'
          % (len(words), len(cave), CAVE_VA, CAVE_VA + len(cave)))
    for ins in dis:
        print('  %08x  %-7s %s' % (ins.address, ins.mnemonic, ins.op_str))

    off_bss = 0x800 + (BSS_END_VA - LINK)
    off_disp = 0x800 + (DISP_VA - LINK)
    off_cave = 0x800 + (CAVE_VA - LINK)

    patch_bss = struct.pack('<I', enc('addiu', '$v1', '$v1', 0x6C54))
    hook = struct.pack('<2I', enc('j', CAVE_VA), 0)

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

        assert rd(off_bss, 4) == bytes.fromhex('b0756324'), 'BSS 终点指令不符'
        assert rd(off_disp, 8) == bytes.fromhex('0e80033c4cb1638c'), '派发点指令不符'
        assert not any(rd(off_cave, DATA_VA - CAVE_VA + 768)), '常驻区不是全零'

        def write_exe(off, data):
            p = 0
            while p < len(data):
                s = EXE_LBA + (off + p) // 2048
                within = USER + (off + p) % 2048
                take = min(len(data) - p, 2048 - (off + p) % 2048)
                out.seek(s * SEC + within)
                out.write(data[p:p + take])
                p += take

        write_exe(off_bss, patch_bss)
        write_exe(off_disp, hook)
        write_exe(off_cave, cave + b'\x00' * (DATA_VA - CAVE_VA - len(cave)) + glyphs)

        from importlib import util as _util
        spec = _util.spec_from_file_location('ps1sector', '99_公共/工具/31_PS1扇区校验.py')
        ps1 = _util.module_from_spec(spec)
        spec.loader.exec_module(ps1)
        secs = {EXE_LBA + off_bss // 2048, EXE_LBA + off_disp // 2048}
        for a in range(off_cave, off_cave + (DATA_VA - CAVE_VA) + 768, 2048):
            secs.add(EXE_LBA + a // 2048)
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
        assert rdex(off_bss, 4) == patch_bss
        assert rdex(off_disp, 8) == hook
        assert rdex(off_cave, len(cave)) == cave
        assert rdex(0x800 + (DATA_VA - LINK), 768) == glyphs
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
