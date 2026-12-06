#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""62_热更新2_内嵌字模.py —— 字模热更新第二版：干掉 CD 读，字模内嵌 exe

为什么改成这样（热更新1 的死因）：
  · 热更新1 用 BIOS A(A5h) CdReadSector 从光盘空闲扇区读字模，实机结果：
    帧计数停在 16384（正好 64 的整数倍 = 第 253 次读盘尝试），读返回值是
    0x800F7F18 这种垃圾值，暂存区全零 → 一次都没读成功，游戏在关卡里卡死。
  · 结论：游戏运行中调 BIOS 同步读盘会把游戏自己的 CD 状态机搞坏。
  · 于是换数据源：exe 链接区 0x8017C000 起 80KB 在静态文件里是全零，7 份不同
    场景的存档运行时也全零（游戏从不写这段），正好拿来内嵌 28KB 字模。
    exe 载入 = 数据自动进 RAM，不需要光驱、不需要额外读取。

本工具做的事：
  1. 取 成品_试验0v7 的 COMNCHAR 字库块 224 行 (0x7000)，给每条带最底行画实线做标记
  2. 把 0x7000 字节写进 exe 文件偏移 0xBC000（运行时 RAM 0x8017C000）
  3. VSync 钩子 0x800D6744 → 代码洞 0x800DA5F8：每 8 帧检查 GPUSTAT(IDLE)，
     GP0(0xA0h) 把 224 行 × 32 字从 0x8017C000 传到 VRAM (x=0, y=32)
  4. EDC/ECC 重算，输出 成品_热更新2/

★与热更新1 的两处修正：
  · w 从 64 字改成 32 字（每行 128 字节 = 32 字；写 64 字会溢出读到 UI 纹理并
    覆盖 VRAM x32~63，必然花屏）
  · 上传总数 224×32 = 7168 字 = 0x7000 字节，和数据量严格对齐

地址体系（实测校准）：
  · exe 链接 0x800C0000，t_size 0x112000 → 写盘偏移 = 0x800 + (VA - 0x800C0000)
  · 存档 RAM 起点 = blob + 0x1A62
  · GPUSTAT bit26 = IDLE（1=可接收命令）；lw 后 sll 5 → bit31，bltz 成立即空闲

用法: python 62_热更新2_内嵌字模.py [输出目录]
"""
import os
import shutil
import struct
import sys
from importlib import util as _util

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_热更新2'
EXE_LBA = 23
SEC, USER = 2352, 24
LINK = 0x800C0000
T_SIZE = 0x112000

HOOK_VA = 0x800D6744        # addiu a0,zero,1 ; syscall   (PsyQ VSync 封装)
RET_VA = 0x800D674C
CAVE_VA = 0x800DA5F8        # 514 字节全零段
CAVE_MAX = 514

COUNTER = 0x801E4900        # +0 帧计数 / +4 上传次数
FONT_VA = 0x8017C000        # ★字模内嵌落点（exe 零区，7 份存档实测全零）
FONT_VA_END = 0x8018F000

MAGIC = 0x4D4D3246          # 'MM2F' 写在字模尾部之后，便于核对
UPLOAD_EVERY = 8            # 每 8 帧上传一次

FONT_BLOCK = 0x2b000
FONT_ROWS_LEN = 0x7000      # 224 行 × 128 字节（= 224×32 字）
ROWS, WORDS_PER_ROW = 224, 32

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
    if mn == 'andi':
        return (0x0C << 26) | (reg(a[1]) << 21) | (reg(a[0]) << 16) | (a[2] & 0xFFFF)
    if mn == 'lw':
        return (0x23 << 26) | (reg(a[2]) << 21) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'sw':
        return (0x2B << 26) | (reg(a[2]) << 21) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'sll':
        return (reg(a[1]) << 16) | (reg(a[0]) << 11) | ((a[2] & 0x1F) << 6)
    if mn in ('beq', 'bne'):
        return ((0x04 if mn == 'beq' else 0x05) << 26) | (reg(a[0]) << 21) | (reg(a[1]) << 16) | (a[2] & 0xFFFF)
    if mn == 'bltz':   # REGIMM op=1，rt 字段固定 0
        return (0x01 << 26) | (reg(a[0]) << 21) | (a[1] & 0xFFFF)
    if mn == 'j':
        return (0x02 << 26) | ((a[0] >> 2) & 0x03FFFFFF)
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
        if mn in ('beq', 'bne', 'bltz'):
            tgt = labels[args[-1]] if isinstance(args[-1], str) else args[-1]
            args[-1] = (tgt - (addr + 4)) >> 2
        elif mn == 'j':
            args[0] = labels[args[0]] if isinstance(args[0], str) else args[0]
        out.append(enc(mn, *args))
        addr += 4
    return out, labels


def build_cave():
    items = [
        # 帧计数
        (None, 'lui', '$t0', COUNTER >> 16),
        (None, 'ori', '$t0', '$t0', COUNTER & 0xFFFF),
        (None, 'lw', '$t1', 0, '$t0'),
        (None, 'addiu', '$t1', '$t1', 1),
        (None, 'sw', '$t1', 0, '$t0'),
        (None, 'andi', '$t2', '$t1', UPLOAD_EVERY - 1),
        (None, 'bne', '$t2', '$zero', 'SKIP'),
        (None, 'nop',),
        # GPUSTAT: bit26 IDLE → sll 5 → bit31
        (None, 'lui', '$t6', 0x1F80),
        (None, 'ori', '$t6', '$t6', 0x1814),
        (None, 'lw', '$t5', 0, '$t6'),
        (None, 'nop',),
        (None, 'sll', '$t5', '$t5', 5),
        (None, 'bltz', '$t5', 'DO'),
        (None, 'nop',),
        (None, 'j', 'SKIP'),
        (None, 'nop',),
        # GP0(0xA0) 上传：xy=(0,32) hw=(h=224,w=32)
        ('DO', 'lui', '$t3', 0xA000),
        (None, 'sw', '$t3', -4, '$t6'),
        (None, 'lui', '$t3', 32),
        (None, 'sw', '$t3', -4, '$t6'),
        (None, 'lui', '$t3', ROWS),
        (None, 'ori', '$t3', '$t3', WORDS_PER_ROW),
        (None, 'sw', '$t3', -4, '$t6'),
        (None, 'lui', '$t7', FONT_VA >> 16),
        (None, 'ori', '$t7', '$t7', FONT_VA & 0xFFFF),
        (None, 'lui', '$t8', (ROWS * WORDS_PER_ROW) >> 16),
        (None, 'ori', '$t8', '$t8', (ROWS * WORDS_PER_ROW) & 0xFFFF),
        ('LOOP', 'lw', '$t9', 0, '$t7'),
        (None, 'nop',),
        (None, 'sw', '$t9', -4, '$t6'),
        (None, 'addiu', '$t7', '$t7', 4),
        (None, 'addiu', '$t8', '$t8', -1),
        (None, 'bne', '$t8', '$zero', 'LOOP'),
        (None, 'nop',),
        # 上传次数
        (None, 'lui', '$t0', COUNTER >> 16),
        (None, 'ori', '$t0', '$t0', COUNTER & 0xFFFF),
        (None, 'lw', '$t1', 4, '$t0'),
        (None, 'addiu', '$t1', '$t1', 1),
        (None, 'sw', '$t1', 4, '$t0'),
        # 重放原指令 + 返回
        ('SKIP', 'addiu', '$a0', '$zero', 1),
        (None, 'syscall',),
        (None, 'j', RET_VA),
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
        if op in (0x04, 0x05, 0x01):
            off = wd & 0xFFFF
            if off >= 0x8000:
                off -= 0x10000
            targets.add(addr + 4 + off * 4)
        elif op == 0x02:
            targets.add((addr & 0xF0000000) | ((wd & 0x3FFFFFF) << 2))
    for want in (labels['SKIP'], labels['DO'], labels['LOOP']):
        assert want in targets, '分支目标 %08x 未出现' % want
    print('代码洞 %d 字节（上限 %d），反汇编 %d 条，分支目标校验通过'
          % (len(words) * 4, CAVE_MAX, len(dis)))


def build_font_data(base_track):
    """按扇区跳读，避免 2352 扇区头混入"""
    with open(base_track, 'rb') as f:
        pac = bytearray()
        for i in range(0x3a000 // 2048 + 1):
            f.seek((163764 + i) * SEC + USER)
            pac += f.read(2048)
    font = bytes(pac[FONT_BLOCK:FONT_BLOCK + 0xF000])
    data = bytearray(font[:FONT_ROWS_LEN])
    if len(data) != FONT_ROWS_LEN:
        raise SystemExit('字库数据长度异常')
    # 标记：每条带最底行整行画实线（band*16+15 行）
    for band in range(ROWS // 16):
        off = (band * 16 + 15) * 128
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
    assert len(font) == FONT_ROWS_LEN
    payload = font + struct.pack('<I', MAGIC)
    print('字模 %d 字节 → 内嵌 exe 偏移 0x%05x（RAM %08x）'
          % (len(font), FONT_VA - LINK, FONT_VA))
    assert FONT_VA + len(payload) < FONT_VA_END, '超出零区'

    hook_off = 0x800 + (HOOK_VA - LINK)
    cave_off = 0x800 + (CAVE_VA - LINK)
    font_off = 0x800 + (FONT_VA - LINK)
    assert font_off % 2048 + len(payload) <= 2048 * ((len(payload) // 2048) + 2)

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
            orig_font = rd(font_off, len(payload))
        assert orig_hook == bytes.fromhex('010004240c000000'), '钩子处不是 addiu/syscall: %s' % orig_hook.hex()
        assert not any(orig_cave), '代码洞非零'
        assert not any(orig_font), '字模落点非零，换地址！'

        def write_exe(off, data):
            """按扇区分段写（可能跨扇区）"""
            secs = set()
            p = 0
            while p < len(data):
                s = EXE_LBA + (off + p) // 2048
                within = USER + (off + p) % 2048
                take = min(len(data) - p, 2048 - (off + p) % 2048)
                out.seek(s * SEC + within)
                out.write(data[p:p + take])
                secs.add(s)
                p += take
            return secs

        secs = set()
        secs |= write_exe(hook_off, hook)
        secs |= write_exe(cave_off, cave)
        secs |= write_exe(font_off, payload)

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
        ok = (rdex(hook_off, 8) == hook and rdex(cave_off, len(cave)) == cave
              and rdex(font_off, len(payload)) == payload)
        print('回读校验（钩子/代码洞/字模）=', ok)
        assert ok, '回读不一致'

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
