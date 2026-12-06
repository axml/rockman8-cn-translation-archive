#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""65_热更新4_VRAM中转.py —— 字模热更新第四版：显存中转，彻底摆脱 RAM

前三版的死因：
  1: BIOS 运行中读盘 → 游戏 CD 状态机被搞坏 → 进关卡卡死
  2: VSync 定时整面上传 → 会污染关卡贴图（字库页非对话时被关卡贴图占用）
  3: 数据源内嵌在 exe 零区 0x8017C000 —— 实机证明**游戏启动时会把它清零**
     （28672 字节全零，hot3_1.sav 实测）→ 上传的全是零 = 左侧闪黑 + 无下划线
     + 每帧 57KB GP0 直写 = 对话非常卡
  ★教训：「全存档皆零」≠ 空闲，可能是游戏清零重灾区

热更新4 的结构：
  · 数据源仍是 exe 内嵌 0x8017C000，但**只在启动入口点用一次**：
    挂钩 0x800C0B3C（exe 第一条指令，游戏任何初始化之前，数据绝对完好），
    GP0(0xA0) 把 224 行字模写进显存空闲区 (384,0)~(447,223)
    （7 份存档热力图证明 x384~575×y0~255 游戏从不写）
  · 文本钩 0x800FB4E0（画字前，每帧一次）改用 **GP0(0x80) 显存→显存拷贝**
    (384,0) → (0,32)，一条命令，GPU 内部完成，不再读 RAM、几乎零开销
  · 计数器挪到代码洞尾部 0x800DA7E0（exe 代码区，游戏不会当堆用）

GP0(0x80) 参数（单位=像素/半字）：
  80000000h, src=(y<<16)|x=0x00000180, dst=(y<<16)|x=0x00200000, wh=0x00E00040

用法: python 65_热更新4_VRAM中转.py [输出目录]
"""
import os
import shutil
import struct
import sys
from importlib import util as _util

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_热更新4'
EXE_LBA = 23
SEC, USER = 2352, 24
LINK = 0x800C0000

HOOK_VSYNC, RET_VSYNC = 0x800D6744, 0x800D674C
HOOK_TEXT, RET_TEXT = 0x800FB4E0, 0x800FB4E8
UV_FUNC = 0x800FB674
HOOK_ENTRY = 0x800C0B3C          # lui v0,0x800f（BSS 清零循环头）
RET_ENTRY = 0x800C0B44
CAVE_VA, CAVE_MAX = 0x800DA5F8, 514

COUNTER = 0x800DA7E0             # 洞尾部（514B 零段 0x800DA5F8~0x800DA7FA 内）
FONT_VA = 0x8017C000             # exe 内嵌（仅启动瞬间用一次）
VRAM_STAGE_X, VRAM_STAGE_Y = 384, 0   # 显存中转区（热力图空闲）
DST_X, DST_Y = 0, 32             # 字库页
ROWS, WORDS_PER_ROW = 224, 32    # 每行 128B = 32 字 = 64 像素
PIX_W = WORDS_PER_ROW * 2        # GP0 像素宽 64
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
    if mn == 'bgez':   # REGIMM op=1, rt=1
        return (0x01 << 26) | (1 << 16) | (reg(a[0]) << 21) | (a[1] & 0xFFFF)
    if mn == 'bltz':
        return (0x01 << 26) | (reg(a[0]) << 21) | (a[1] & 0xFFFF)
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
        elif mn in ('j', 'jal'):
            args[0] = labels[args[0]] if isinstance(args[0], str) else args[0]
        out.append(enc(mn, *args))
        addr += 4
    return out, labels


def build_cave():
    items = [
        # ===== A：启动入口钩（一次性：GPUSTAT 等待 + A0 上传到显存中转区）=====
        ('ENTRY', 'lui', '$t6', 0x1F80),
        (None, 'ori', '$t6', '$t6', 0x1814),
        ('WAIT', 'lw', '$t5', 0, '$t6'),
        (None, 'nop',),
        (None, 'sll', '$t5', '$t5', 5),
        (None, 'bgez', '$t5', 'WAIT'),       # bit31=0 → GPU 忙 → 等待
        (None, 'nop',),
        (None, 'lui', '$t3', 0xA000),
        (None, 'sw', '$t3', -4, '$t6'),
        (None, 'ori', '$t3', '$zero', VRAM_STAGE_X),        # y=0, x=384
        (None, 'sw', '$t3', -4, '$t6'),
        (None, 'lui', '$t3', ROWS),                          # h=224
        (None, 'ori', '$t3', '$t3', PIX_W),                  # w=64 像素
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
        (None, 'lui', '$v0', 0x800f),                        # 重放 lui v0,0x800f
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

        # ===== C：文本排版钩（画字前 VRAM→VRAM，每帧一次）=====
        ('TXT', 'lui', '$t0', COUNTER >> 16),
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
        (None, 'bltz', '$t5', 'DOT'),
        (None, 'nop',),
        (None, 'j', 'SKIPT'),
        (None, 'nop',),
        # GP0(0x80): src(384,0) dst(0,32) w=64 h=224
        ('DOT', 'lui', '$t3', 0x8000),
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
    for want in (labels['WAIT'], labels['LOOP'],
                 labels['DOT'], labels['SKIPT'], UV_FUNC, RET_TEXT, RET_ENTRY, RET_VSYNC):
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
    # 入口钩：j ENTRY 覆盖 lui v0,0x800f；延迟槽 addiu v0,v0,0x5e0 保留不动
    hook_e = struct.pack('<I', enc('j', labels['ENTRY']))

    font = build_font_data(BASE)
    payload = font + struct.pack('<I', 0x4D4D3446)   # 'MM4F'

    offs = {
        'vsync钩': 0x800 + (HOOK_VSYNC - LINK),
        '文本钩': 0x800 + (HOOK_TEXT - LINK),
        '入口钩': 0x800 + (HOOK_ENTRY - LINK),
        '代码洞': 0x800 + (CAVE_VA - LINK),
        '字模': 0x800 + (FONT_VA - LINK),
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
            assert rd(offs['入口钩'], 4) == bytes.fromhex('0f80023c'), '入口处不是 lui v0,0x800f'
            assert not any(rd(offs['代码洞'], len(cave)))
            assert not any(rd(offs['字模'], len(payload)))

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
        secs |= write_exe(offs['字模'], payload)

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
              and rdex(offs['代码洞'], len(cave)) == cave
              and rdex(offs['字模'], len(payload)) == payload)
        print('回读校验 =', ok)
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
