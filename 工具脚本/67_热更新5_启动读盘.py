#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""67_热更新5_启动读盘.py —— 字模热更新第五版：启动时读盘（BIOS 引导语境）

各版死因回顾：
  1: 游戏运行中 BIOS 读盘 → CD 状态机被搞坏 → 进关卡卡死
  2: VSync 定时整面上传 → 污染关卡贴图
  3: exe 零区数据源被游戏清零 → 上传全零 → 左侧闪黑 + 卡
  4: 启动时写显存 (384,0) → 压到开场动画的缓冲 → 动画乱码，字模也被覆盖
  ★热更新5：
  · 启动钩（exe 第一条指令处）：BIOS A(A5h) CdReadSector 同步读 15 扇区
    （LBA 173819，字模+魔数 'MM5F'）→ RAM 0x801E8000 → 校验魔数。
    启动时读盘是 BIOS 引导常态（游戏尚未接管 CD），不会触发热更新1 的死锁；
    读失败也只置失败标志、不再重试（绝不反复读盘）。
  · RAM 暂存 0x801E8000：与实测存活的计数器 0x801E4900 同段（全存档皆零段）。
  · 文本钩（第一次画字时）：GP0(0xA0) 把 0x801E8000 上传到显存中转区 (384,0)，
    一次性置"已上传"标志；此后每帧（去重）GP0(0x80) 显存→显存拷贝 (384,0)→(0,32)。
    首传时机=第一次画字 ⇒ 开场动画必已结束，不再乱码。

计数器布局：
  0x801E4900 +0 帧数  +4 拷贝次数  +8 上次拷贝帧号  +C 读盘返回值
  0x801E4914   标志A: 1=读盘成功  2=读盘失败
  0x801E4918   标志B: 1=中转区已上传
  0x801E4920   启动钩 ra 暂存
  0x801E8000   字模 0x7000 + 魔数

用法: python 67_热更新5_启动读盘.py [输出目录]
"""
import os
import shutil
import struct
import sys
from importlib import util as _util

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_热更新5'
EXE_LBA = 23
SEC, USER = 2352, 24
LINK = 0x800C0000

HOOK_VSYNC, RET_VSYNC = 0x800D6744, 0x800D674C
HOOK_TEXT, RET_TEXT = 0x800FB4E0, 0x800FB4E8
UV_FUNC = 0x800FB674
HOOK_ENTRY = 0x800C0B3C
RET_ENTRY = 0x800C0B44
CAVE_VA, CAVE_MAX = 0x800DA5F8, 514

COUNTER = 0x801E4900          # +0帧 +4拷贝次数 +8上次帧 +C读盘返回
FLAG_A = 0x801E4914           # 1=读盘成功 2=失败
FLAG_B = 0x801E4918           # 1=中转区已上传
SAVE_RA = 0x801E4920
BUF = 0x801E8000              # 字模暂存（0x7000+魔数）
DATA_LBA, DATA_SECTORS = 173819, 15
MAGIC = 0x4D4D3546            # 'MM5F'
VRAM_STAGE_X, VRAM_STAGE_Y = 384, 0
DST_Y = 32
ROWS, WORDS_PER_ROW = 224, 32
PIX_W = 64
FONT_BLOCK = 0x2b000
FONT_ROWS_LEN = 0x7000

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
    if mn == 'lw':
        return (0x23 << 26) | (reg(a[2]) << 21) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'sw':
        return (0x2B << 26) | (reg(a[2]) << 21) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'sll':
        return (reg(a[1]) << 16) | (reg(a[0]) << 11) | ((a[2] & 0x1F) << 6)
    if mn in ('beq', 'bne'):
        return ((0x04 if mn == 'beq' else 0x05) << 26) | (reg(a[0]) << 21) | (reg(a[1]) << 16) | (a[2] & 0xFFFF)
    if mn == 'bgez':
        return (0x01 << 26) | (1 << 16) | (reg(a[0]) << 21) | (a[1] & 0xFFFF)
    if mn == 'bltz':
        return (0x01 << 26) | (reg(a[0]) << 21) | (a[1] & 0xFFFF)
    if mn in ('j', 'jal'):
        return ((0x02 if mn == 'j' else 0x03) << 26) | ((a[0] >> 2) & 0x03FFFFFF)
    if mn == 'jalr':
        return (reg(a[0]) << 21) | 0x09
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
        elif mn in ('j', 'jal'):
            args[0] = labels[args[0]] if isinstance(args[0], str) else args[0]
        out.append(enc(mn, *args))
        addr += 4
    return out, labels


def a0_upload(dst_x, dst_y, w, h, src_va, tag):
    return [
        (tag, 'lui', '$t3', 0xA000),
        (None, 'sw', '$t3', -4, '$t6'),
        (None, 'ori', '$t3', '$zero', (dst_y << 16) | dst_x if dst_y else dst_x),
        (None, 'sw', '$t3', -4, '$t6'),
        (None, 'lui', '$t3', h),
        (None, 'ori', '$t3', '$t3', w),
        (None, 'sw', '$t3', -4, '$t6'),
        (None, 'lui', '$t7', src_va >> 16),
        (None, 'ori', '$t7', '$t7', src_va & 0xFFFF),
        (None, 'lui', '$t8', (ROWS * WORDS_PER_ROW) >> 16),
        (None, 'ori', '$t8', '$t8', (ROWS * WORDS_PER_ROW) & 0xFFFF),
        ('L' + tag, 'lw', '$t9', 0, '$t7'),
        (None, 'nop',),
        (None, 'sw', '$t9', -4, '$t6'),
        (None, 'addiu', '$t7', '$t7', 4),
        (None, 'addiu', '$t8', '$t8', -1),
        (None, 'bne', '$t8', '$zero', 'L' + tag),
        (None, 'nop',),
    ]


def build_cave():
    items = [
        # ===== A：启动钩 —— BIOS 读盘 → RAM 暂存 → 校验魔数 =====
        ('ENTRY', 'lui', '$t0', SAVE_RA >> 16),
        (None, 'ori', '$t0', '$t0', SAVE_RA & 0xFFFF),
        (None, 'sw', '$ra', 0, '$t0'),
        (None, 'addiu', '$a0', '$zero', DATA_SECTORS),
        (None, 'lui', '$a1', DATA_LBA >> 16),
        (None, 'ori', '$a1', '$a1', DATA_LBA & 0xFFFF),
        (None, 'lui', '$a2', BUF >> 16),
        (None, 'ori', '$a2', '$a2', BUF & 0xFFFF),
        (None, 'addiu', '$t1', '$zero', 0xA5),
        (None, 'addiu', '$t2', '$zero', 0xA0),
        (None, 'jalr', '$t2'),
        (None, 'nop',),
        (None, 'lui', '$t0', SAVE_RA >> 16),
        (None, 'ori', '$t0', '$t0', SAVE_RA & 0xFFFF),
        (None, 'lw', '$ra', 0, '$t0'),
        (None, 'lui', '$t0', COUNTER >> 16),
        (None, 'ori', '$t0', '$t0', COUNTER & 0xFFFF),
        (None, 'sw', '$v0', 0xC, '$t0'),
        (None, 'lui', '$t3', BUF >> 16),
        (None, 'ori', '$t3', '$t3', BUF & 0xFFFF),
        (None, 'lw', '$t4', FONT_ROWS_LEN, '$t3'),
        (None, 'lui', '$t5', MAGIC >> 16),
        (None, 'ori', '$t5', '$t5', MAGIC & 0xFFFF),
        (None, 'lui', '$t0', FLAG_A >> 16),
        (None, 'ori', '$t0', '$t0', FLAG_A & 0xFFFF),
        (None, 'addiu', '$t6', '$zero', 2),
        (None, 'bne', '$t4', '$t5', 'FAIL'),
        (None, 'nop',),
        (None, 'addiu', '$t6', '$zero', 1),
        ('FAIL', 'sw', '$t6', 0, '$t0'),
        (None, 'lui', '$v0', 0x800f),
        (None, 'j', RET_ENTRY),
        (None, 'nop',),

        # ===== B：VSync 钩（帧号）=====
        ('VSY', 'lui', '$t0', COUNTER >> 16),
        (None, 'ori', '$t0', '$t0', COUNTER & 0xFFFF),
        (None, 'lw', '$t1', 0, '$t0'),
        (None, 'addiu', '$t1', '$t1', 1),
        (None, 'sw', '$t1', 0, '$t0'),
        (None, 'addiu', '$a0', '$zero', 1),
        (None, 'syscall',),
        (None, 'j', RET_VSYNC),
        (None, 'nop',),

        # ===== C：文本钩 —— 首次画字时 A0 上传，之后每帧显存→显存 =====
        ('TXT', 'lui', '$t0', FLAG_A >> 16),
        (None, 'ori', '$t0', '$t0', FLAG_A & 0xFFFF),
        (None, 'lw', '$t3', 0, '$t0'),
        (None, 'addiu', '$t5', '$zero', 2),
        (None, 'beq', '$t3', '$t5', 'SKIPT'),       # 读盘失败 → 放弃
        (None, 'nop',),
        (None, 'lui', '$t0', FLAG_B >> 16),
        (None, 'ori', '$t0', '$t0', FLAG_B & 0xFFFF),
        (None, 'lw', '$t4', 0, '$t0'),
        (None, 'bne', '$t4', '$zero', 'COPY'),      # 已上传 → 走拷贝
        (None, 'nop',),
        # 首次：GP0(A0) RAM 0x801E8000 → (384,0)
        (None, 'lui', '$t6', 0x1F80),
        (None, 'ori', '$t6', '$t6', 0x1814),
        (None, 'lw', '$t5', 0, '$t6'),
        (None, 'nop',),
        (None, 'sll', '$t5', '$t5', 5),
        (None, 'bltz', '$t5', 'U'),
        (None, 'nop',),
        (None, 'j', 'SKIPT'),
        (None, 'nop',),
    ] + a0_upload(VRAM_STAGE_X, VRAM_STAGE_Y, PIX_W, ROWS, BUF, 'U') + [
        (None, 'lui', '$t0', FLAG_B >> 16),
        (None, 'ori', '$t0', '$t0', FLAG_B & 0xFFFF),
        (None, 'addiu', '$t4', '$zero', 1),
        (None, 'sw', '$t4', 0, '$t0'),
        (None, 'j', 'SKIPT'),
        (None, 'nop',),
        # 之后每帧（帧号去重）：GP0(80) (384,0) → (0,32)
        ('COPY', 'lui', '$t0', COUNTER >> 16),
        (None, 'ori', '$t0', '$t0', COUNTER & 0xFFFF),
        (None, 'lw', '$t1', 0, '$t0'),
        (None, 'lw', '$t2', 8, '$t0'),
        (None, 'beq', '$t1', '$t2', 'SKIPT'),
        (None, 'nop',),
        (None, 'lui', '$t6', 0x1F80),
        (None, 'ori', '$t6', '$t6', 0x1814),
        (None, 'lw', '$t5', 0, '$t6'),
        (None, 'nop',),
        (None, 'sll', '$t5', '$t5', 5),
        (None, 'bltz', '$t5', 'DOC'),
        (None, 'nop',),
        (None, 'j', 'SKIPT'),
        (None, 'nop',),
        ('DOC', 'lui', '$t3', 0x8000),
        (None, 'sw', '$t3', -4, '$t6'),
        (None, 'ori', '$t3', '$zero', VRAM_STAGE_X),
        (None, 'sw', '$t3', -4, '$t6'),
        (None, 'lui', '$t3', DST_Y),
        (None, 'sw', '$t3', -4, '$t6'),
        (None, 'lui', '$t3', ROWS),
        (None, 'ori', '$t3', '$t3', PIX_W),
        (None, 'sw', '$t3', -4, '$t6'),
        (None, 'sw', '$t1', 8, '$t0'),
        (None, 'lw', '$t2', 4, '$t0'),
        (None, 'addiu', '$t2', '$t2', 1),
        (None, 'sw', '$t2', 4, '$t0'),
        ('SKIPT', 'jal', UV_FUNC),
        (None, 'nop',),
        (None, 'j', RET_TEXT),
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
        elif op in (0x02, 0x03):
            targets.add((addr & 0xF0000000) | ((wd & 0x3FFFFFF) << 2))
    for want in (labels['LU'], labels['FAIL'], labels['DOC'], labels['U'], labels['SKIPT'],
                 UV_FUNC, RET_TEXT, RET_ENTRY, RET_VSYNC):
        assert want in targets, '目标 %08x 未出现' % want
    print('代码洞 %d/%d 字节，%d 条指令，跳转目标校验通过' % (len(words) * 4, CAVE_MAX, len(dis)))


def build_font_data(base_track):
    with open(base_track, 'rb') as f:
        pac = bytearray()
        for i in range(0x3a000 // 2048 + 1):
            f.seek((163764 + i) * SEC + USER)
            pac += f.read(2048)
    data = bytearray(pac[FONT_BLOCK:FONT_BLOCK + FONT_ROWS_LEN])
    assert len(data) == FONT_ROWS_LEN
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
    hook_v = struct.pack('<2I', enc('j', labels['VSY']), 0)
    hook_t = struct.pack('<I', enc('j', labels['TXT']))
    hook_e = struct.pack('<I', enc('j', labels['ENTRY']))

    font = build_font_data(BASE)
    payload = font + struct.pack('<I', MAGIC)
    assert len(payload) <= DATA_SECTORS * 2048

    offs = {
        'vsync钩': 0x800 + (HOOK_VSYNC - LINK),
        '文本钩': 0x800 + (HOOK_TEXT - LINK),
        '入口钩': 0x800 + (HOOK_ENTRY - LINK),
        '代码洞': 0x800 + (CAVE_VA - LINK),
    }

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
            assert rd(offs['vsync钩'], 8) == bytes.fromhex('010004240c000000')
            assert rd(offs['文本钩'], 4) == bytes.fromhex('9ded030c')
            assert rd(offs['入口钩'], 4) == bytes.fromhex('0f80023c')
            assert not any(rd(offs['代码洞'], len(cave)))
            # 光盘空闲区应为零
            chk = bytearray()
            for i in range(DATA_SECTORS):
                out.seek((DATA_LBA + i) * SEC + USER)
                chk += out.read(2048)
            assert not any(chk[:len(payload)]), 'LBA %d 不是空闲区' % DATA_LBA
            print('光盘空闲区 LBA %d 确认为零' % DATA_LBA)

        def write_exe(off, data):
            secs, p = set(), 0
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
        secs |= write_exe(offs['vsync钩'], hook_v)
        secs |= write_exe(offs['文本钩'], hook_t)
        secs |= write_exe(offs['入口钩'], hook_e)
        secs |= write_exe(offs['代码洞'], cave)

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
        ok = (rdex(offs['vsync钩'], 8) == hook_v and rdex(offs['文本钩'], 4) == hook_t
              and rdex(offs['入口钩'], 4) == hook_e
              and rdex(offs['代码洞'], len(cave)) == cave)
        for i in range(DATA_SECTORS):
            ok = ok and rdex(0, 0) if False else ok
        back = bytearray()
        for i in range(DATA_SECTORS):
            f.seek((DATA_LBA + i) * SEC + USER)
            back += f.read(2048)
        ok = ok and bytes(back[:len(payload)]) == payload
        print('回读校验（三钩/代码洞/光盘字模）=', ok)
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


if __name__ == '__main__':
    main()
