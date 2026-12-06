#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""60_字模热更新.py —— 字库自助热更新（CD→RAM→VRAM）

思路（为什么这么做）：
  · 224 格字库是全游戏唯一的一份，字体从 COMNCHAR.PAC 上传，静态找不到上传点
  · 但 CPU 直写 GP0 已被实机验证可行（诊断7 红方块）
  · 于是：字模不再挤进 exe，而是放在光盘空闲扇区；运行时用 BIOS A(A5h)
    CdReadSector 同步读进 RAM 暂存区，再用 GP0(0xA0h) 上传到显存字库区
  · 这样字库可以随便扩、随便换（每关一套字体），不再受 exe 体积限制

本工具做的事（第一版验证）：
  1. 取 成品_试验0v7 的 COMNCHAR 字库块，(0,32) 起的 224 行 = 0x7000 字节
  2. 给每一带（band）最底行画一条实线（标记），用于肉眼确认“显存里就是这份数据”
  3. 数据 + 魔数 'MM8F' 写进光盘空闲扇区 LBA 173819（15 扇区）
  4. exe 挂 VSync 钩子 0x800D6744 → 代码洞 0x800DA5F8：
       · 计数；进入游戏 10 秒后，每 64 帧尝试一次
       · RAM 暂存区 0x801E8000 的魔数不对 → 调 BIOS CdReadSector(15, 173819, buf)
       · 魔数对 → GP0(0xA0h) 把 224 行×64 字 上传到显存 (0,32)
  5. EDC/ECC 重算，输出 成品_热更新1/

地址体系（已实测校准）：
  · exe 运行时载入在链接地址 0x800C0000；写盘偏移 = 0x800 + (VA - 0x800C0000)
  · 存档里 RAM 起点 = blob + 0x1A62
  · GPUSTAT bit26 = IDLE(可接收命令) = 1

用法: python 60_字模热更新.py [输出目录]
"""
import os
import shutil
import struct
import sys
from importlib import util as _util

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_热更新1'
EXE_LBA = 23
SEC, USER = 2352, 24
LINK = 0x800C0000

HOOK_VA = 0x800D6744        # addiu a0,zero,1 ; syscall   (PsyQ VSync 封装)
RET_VA = 0x800D674C         # 原 syscall 之后
CAVE_VA = 0x800DA5F8        # 514 字节全零段
CAVE_MAX = 514

COUNTER = 0x801E4900        # 帧计数(+0) / 读盘返回(+8) / 上次 ra(+0xC)（0x801E4814 起为全零段）
BUF = 0x801E8000            # RAM 暂存区（8 份存档均全零，96KB 段内）
DATA_LBA = 173819           # 光盘空闲扇区起点（原盘 150 扇区全零）
DATA_SECTORS = 15           # 0x7000 数据 + 魔数
MAGIC = 0x4D4D3846          # 'MM8F'
FRAME_MIN = 300             # 进游戏约 10 秒后才开始尝试读盘
FRAME_MASK = 0x3F           # 每 64 帧一次

FONT_BLOCK = 0x2b000
FONT_ROWS_OFF = 0           # ★文件行 0..223 = 显存 y 32..255（V=band*16+0x20，文件行与显存行差 32）
FONT_ROWS_LEN = 0x7000      # 224 行 × 128 字节

# ---------------- 迷你汇编 ----------------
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
    if mn == 'sltiu':
        return (0x0B << 26) | (reg(a[1]) << 21) | (reg(a[0]) << 16) | (a[2] & 0xFFFF)
    if mn == 'andi':
        return (0x0C << 26) | (reg(a[1]) << 21) | (reg(a[0]) << 16) | (a[2] & 0xFFFF)
    if mn == 'addu':   # addu rd, rs, rt   (SPECIAL funct=0x21)
        return (reg(a[1]) << 21) | (reg(a[2]) << 16) | (reg(a[0]) << 11) | 0x21
    if mn == 'lw':
        return (0x23 << 26) | (reg(a[2]) << 21) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'sw':
        return (0x2B << 26) | (reg(a[2]) << 21) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'sll':    # sll rd, rt, sa   (sa 在 bit6-10, funct=0)
        return (reg(a[1]) << 16) | (reg(a[0]) << 11) | ((a[2] & 0x1F) << 6)
    if mn == 'jalr':
        return (reg(a[0]) << 21) | 0x09
    if mn in ('beq', 'bne'):
        return ((0x04 if mn == 'beq' else 0x05) << 26) | (reg(a[0]) << 21) | (reg(a[1]) << 16) | (a[2] & 0xFFFF)
    if mn == 'bltz':   # REGIMM op=1
        return (0x01 << 26) | (reg(a[0]) << 21) | (a[1] & 0xFFFF)
    if mn == 'j':
        return (0x02 << 26) | ((a[0] >> 2) & 0x03FFFFFF)
    raise ValueError(mn)


def asm(items, base):
    """items: [(label|None, mnemonic, *args)]; 分支/跳转目标可写标签名"""
    labels, addr = {}, base
    for it in items:
        if it[0]:
            labels[it[0]] = addr
        addr += 4
    out, addr = [], base
    for it in items:
        lbl, mn, args = it[0], it[1], list(it[2:])
        if mn in ('beq', 'bne', 'bltz'):
            tgt = labels[args[-1]] if isinstance(args[-1], str) else args[-1]
            args[-1] = (tgt - (addr + 4)) >> 2
        elif mn == 'j':
            args[0] = labels[args[0]] if isinstance(args[0], str) else args[0]
        out.append(enc(mn, *args))
        addr += 4
    return out, labels


def build_cave():
    L = CAVE_VA
    items = [
        (None, 'lui', '$t0', COUNTER >> 16),
        (None, 'ori', '$t0', '$t0', COUNTER & 0xFFFF),
        (None, 'lw', '$t1', 0, '$t0'),
        (None, 'addiu', '$t1', '$t1', 1),
        (None, 'sw', '$t1', 0, '$t0'),
        (None, 'sltiu', '$t2', '$t1', FRAME_MIN - 1),
        (None, 'bne', '$t2', '$zero', 'SKIP'),      # 计数不足 → 直接跳
        (None, 'nop',),
        (None, 'andi', '$t2', '$t1', FRAME_MASK),
        (None, 'bne', '$t2', '$zero', 'SKIP'),      # 非周期点 → 跳
        (None, 'nop',),
        (None, 'lui', '$t2', BUF >> 16),
        (None, 'ori', '$t2', '$t2', BUF & 0xFFFF),
        (None, 'lw', '$t3', 0x7000, '$t2'),
        (None, 'lui', '$t4', MAGIC >> 16),
        (None, 'ori', '$t4', '$t4', MAGIC & 0xFFFF),
        (None, 'beq', '$t3', '$t4', 'UPLOAD'),      # 数据已在 → 直接上传
        (None, 'nop',),
        # --- 读盘：BIOS A(A5h) CdReadSector(count, sector, buffer) ---
        (None, 'lui', '$t5', 0x801E),
        (None, 'ori', '$t5', '$t5', 0x4908),
        (None, 'sw', '$ra', 0, '$t5'),              # BIOS 会改写 ra，先存
        (None, 'addiu', '$a0', '$zero', DATA_SECTORS),
        (None, 'lui', '$a1', DATA_LBA >> 16),
        (None, 'ori', '$a1', '$a1', DATA_LBA & 0xFFFF),
        (None, 'addu', '$a2', '$t2', '$zero'),
        (None, 'addiu', '$t1', '$zero', 0xA5),      # 函数号
        (None, 'addiu', '$t2', '$zero', 0xA0),      # A0 向量
        (None, 'jalr', '$t2'),
        (None, 'nop',),
        (None, 'lui', '$t5', 0x801E),
        (None, 'ori', '$t5', '$t5', 0x4908),
        (None, 'lw', '$ra', 0, '$t5'),
        (None, 'lui', '$t0', COUNTER >> 16),
        (None, 'ori', '$t0', '$t0', COUNTER & 0xFFFF),
        (None, 'sw', '$v0', 8, '$t0'),              # 记录返回值
        (None, 'lui', '$t2', BUF >> 16),
        (None, 'ori', '$t2', '$t2', BUF & 0xFFFF),
        (None, 'lw', '$t3', 0x7000, '$t2'),
        (None, 'lui', '$t4', MAGIC >> 16),
        (None, 'ori', '$t4', '$t4', MAGIC & 0xFFFF),
        (None, 'bne', '$t3', '$t4', 'SKIP'),        # 读失败 → 跳过
        (None, 'nop',),
        # --- 上传 GP0(0xA0h)：x=0 y=32 w=64字 h=224行 ---
        ('UPLOAD', 'lui', '$at', 0x1F80),
        (None, 'lw', '$t5', 0x1814, '$at'),
        (None, 'nop',),
        (None, 'sll', '$t5', '$t5', 5),             # bit26 IDLE → bit31
        (None, 'bltz', '$t5', 'DO'),
        (None, 'nop',),
        (None, 'j', 'SKIP'),                        # GPU 忙 → 下帧再来
        (None, 'nop',),
        ('DO', 'lui', '$t6', 0xA000),
        (None, 'sw', '$t6', 0x1810, '$at'),
        (None, 'lui', '$t6', 32),                   # xy = (32<<16)|0
        (None, 'sw', '$t6', 0x1810, '$at'),
        (None, 'lui', '$t6', 224),
        (None, 'ori', '$t6', '$t6', 64),            # h=224, w=64
        (None, 'sw', '$t6', 0x1810, '$at'),
        (None, 'lui', '$t7', BUF >> 16),
        (None, 'ori', '$t7', '$t7', BUF & 0xFFFF),
        (None, 'lui', '$t8', 0),
        (None, 'ori', '$t8', '$t8', 224 * 64),      # 14336 字
        ('LOOP', 'lw', '$t9', 0, '$t7'),
        (None, 'nop',),
        (None, 'sw', '$t9', 0x1810, '$at'),
        (None, 'addiu', '$t7', '$t7', 4),
        (None, 'addiu', '$t8', '$t8', -1),
        (None, 'bne', '$t8', '$zero', 'LOOP'),
        (None, 'nop',),
        # --- 重放原指令并返回 ---
        ('SKIP', 'addiu', '$a0', '$zero', 1),
        (None, 'syscall',),
        (None, 'j', RET_VA),
        (None, 'nop',),
    ]
    words, labels = asm(items, L)
    return words, labels


def verify(words, labels):
    import capstone
    assert len(words) * 4 <= CAVE_MAX, '代码洞超长 %d' % (len(words) * 4)
    md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    raw = struct.pack('<%dI' % len(words), *words)
    dis = list(md.disasm(raw, CAVE_VA))
    assert len(dis) == len(words), '有指令未能反汇编 (%d/%d)' % (len(dis), len(words))
    # 自行解码分支目标（不依赖 capstone detail）
    targets = set()
    for i, wd in enumerate(words):
        op = wd >> 26
        addr = CAVE_VA + i * 4
        if op in (0x04, 0x05, 0x01):
            off = wd & 0xFFFF
            if off >= 0x8000:
                off -= 0x10000
            targets.add(addr + 4 + off * 4)
        elif op == 0x02:
            targets.add(((addr & 0xF0000000) | ((wd & 0x3FFFFFF) << 2)))
    for want in (labels['SKIP'], labels['UPLOAD'], labels['DO'], labels['LOOP']):
        assert want in targets, '分支目标 %08x 未出现' % want
    print('代码洞 %d 字节，反汇编 %d 条，分支目标校验通过' % (len(words) * 4, len(dis)))


def build_font_data(base_track):
    # ★必须按扇区读（每扇区只有 2048 字节用户数据，连续读会错位）
    with open(base_track, 'rb') as f:
        pac = bytearray()
        for i in range(0x3a000 // 2048):
            f.seek((163764 + i) * SEC + USER)
            pac += f.read(2048)
    font = bytes(pac[FONT_BLOCK:FONT_BLOCK + 0xF000])
    data = bytearray(font[FONT_ROWS_OFF:FONT_ROWS_OFF + FONT_ROWS_LEN])
    # 标记：每条带（band）最底行整行画实线
    for band in range(14):
        row = band * 16 + 15
        off = row * 128
        data[off:off + 128] = b'\x77' * 128
    return bytes(data)


def main():
    spec = _util.spec_from_file_location('ps1sector', '99_公共/工具/31_PS1扇区校验.py')
    ps1 = _util.module_from_spec(spec)
    spec.loader.exec_module(ps1)

    words, labels = build_cave()
    verify(words, labels)
    cave = struct.pack('<%dI' % len(words), *words)
    hook = struct.pack('<2I', enc('j', CAVE_VA), 0)

    font = build_font_data(BASE)
    assert len(font) == 0x7000
    payload = font + struct.pack('<I', MAGIC)
    print('字模数据 %d 字节 + 魔数 → LBA %d 起 %d 扇区' % (len(font), DATA_LBA, DATA_SECTORS))

    hook_off = 0x800 + (HOOK_VA - LINK)
    cave_off = 0x800 + (CAVE_VA - LINK)

    os.makedirs(OUT_DIR, exist_ok=True)
    out_t1 = os.path.join(OUT_DIR, 'Rockman 8 (CN) (Track 1).bin')
    shutil.copyfile(BASE, out_t1)

    with open(out_t1, 'r+b') as out:
        with open(BASE, 'rb') as f:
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
            orig_hook = rd(hook_off, 8)
            orig_cave = rd(cave_off, len(cave))
        assert orig_hook == bytes.fromhex('010004240c000000'), '钩子处不是 addiu/syscall: %s' % orig_hook.hex()
        assert not any(orig_cave), '代码洞非零'

        def write_exe(off, data):
            s = EXE_LBA + off // 2048
            within = USER + off % 2048
            assert within + len(data) <= 2048, '跨扇区写入未处理'
            out.seek(s * SEC + within)
            out.write(data)
            return s

        secs = {write_exe(hook_off, hook), write_exe(cave_off, cave)}

        # 字模数据写进光盘空闲扇区
        body = payload + b'\x00' * (DATA_SECTORS * 2048 - len(payload))
        for i in range(DATA_SECTORS):
            out.seek((DATA_LBA + i) * SEC + USER)
            out.write(body[i * 2048:(i + 1) * 2048])
            secs.add(DATA_LBA + i)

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
        print('钩子回读一致 =', rdex(hook_off, 8) == hook)
        print('代码洞回读一致 =', rdex(cave_off, len(cave)) == cave)
        back = bytearray()
        for i in range(DATA_SECTORS):
            f.seek((DATA_LBA + i) * SEC + USER)
            back += f.read(2048)
        back = bytes(back[:len(payload)])
        print('字模回读一致 =', back == payload)
        print('魔数 =', back[0x7000:0x7004].hex())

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
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    print('\n--- 代码洞反汇编 ---')
    for ins in md.disasm(cave, CAVE_VA):
        print('  %08x  %-8s %s' % (ins.address, ins.mnemonic, ins.op_str))


if __name__ == '__main__':
    main()
