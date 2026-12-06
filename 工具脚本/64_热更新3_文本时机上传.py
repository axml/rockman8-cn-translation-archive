#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""64_热更新3_文本时机上传.py —— 字模热更新第三版：挂在"画字前"而不是 VSync

三版演进（每版都是被实机结果逼出来的）：
  热更新1：VSync 每 64 帧 → BIOS CdReadSector 从光盘读字模。
           实机卡死在关卡 → 帧计数停在 16384（64 的倍数），读返回值是垃圾，
           暂存区全零：BIOS 读盘把游戏的 CD 状态机搞坏。**弃用光驱**。
  热更新2：字模内嵌 exe 零区 0x8017C000，VSync 每 8 帧 GP0 上传。
           但字库页在非对话时被关卡贴图占用 → 每 8 帧写回会污染关卡画面。
  ★热更新3（本工具）：
           · 数据源：exe 零区内嵌（无条件、无光驱、无怕丢）
           · 上传时机：钩 0x800FB4E0（文本排版循环里 `jal 0x800FB674`，字符码→UV），
             即"每个字符绘制之前"；每帧只上传一次
           · 于是：非文本时一个字都不写，文本出现时抢在绘制前把字模灌进 VRAM

关键指令细节：
  · 0x800FB4E0 = jal 0x800FB674，0x800FB4E4 = sh $v0,0xe($s0) 是它的延迟槽。
    把 jal 换成 j CAVE，延迟槽 sh 会被 j 的延迟槽自动执行 → 无需重放、顺序不变
  · 代码洞返回时重放 jal 0x800FB674（ra 指向洞内下一条），返回后再 j 0x800FB4E8
  · GP0(0xA0h)：xy=(x=0,y=32)，hw=(h=224,w=32)，7168 字 = 0x7000 字节
    （热更新1 写 w=64 是错的，会溢出到 UI 纹理区）

用法: python 64_热更新3_文本时机上传.py [输出目录]
"""
import os
import shutil
import struct
import sys
from importlib import util as _util

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_热更新3'
EXE_LBA = 23
SEC, USER = 2352, 24
LINK = 0x800C0000

HOOK_VSYNC, RET_VSYNC = 0x800D6744, 0x800D674C   # addiu a0,zero,1 ; syscall
HOOK_TEXT, RET_TEXT = 0x800FB4E0, 0x800FB4E8     # jal 0x800FB674 (+ 延迟槽 sh)
UV_FUNC = 0x800FB674
CAVE_VA, CAVE_MAX = 0x800DA5F8, 514

COUNTER = 0x801E4900        # +0 帧计数 / +4 上传次数 / +8 上次上传帧号
FONT_VA = 0x8017C000        # exe 零区（7 份存档实测全零）
FONT_VA_END = 0x8018F000
MAGIC = 0x4D4D3346          # 'MM3F'
ROWS, WORDS_PER_ROW = 224, 32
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
        if mn in ('beq', 'bne', 'bltz'):
            tgt = labels[args[-1]] if isinstance(args[-1], str) else args[-1]
            args[-1] = (tgt - (addr + 4)) >> 2
        elif mn in ('j', 'jal'):
            args[0] = labels[args[0]] if isinstance(args[0], str) else args[0]
        out.append(enc(mn, *args))
        addr += 4
    return out, labels


def upload_block(do_label):
    """GP0(0xA0) 上传 224 行 × 32 字；输入 $t6 = GPUSTAT 地址"""
    return [
        (do_label, 'lui', '$t3', 0xA000),
        (None, 'sw', '$t3', -4, '$t6'),
        (None, 'lui', '$t3', 32),                    # y=32, x=0
        (None, 'sw', '$t3', -4, '$t6'),
        (None, 'lui', '$t3', ROWS),                  # h=224
        (None, 'ori', '$t3', '$t3', WORDS_PER_ROW),  # w=32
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
    ]


def build_cave():
    items = [
        # ===== A 段：VSync 钩（只维护帧号）=====
        (None, 'lui', '$t0', COUNTER >> 16),
        (None, 'ori', '$t0', '$t0', COUNTER & 0xFFFF),
        (None, 'lw', '$t1', 0, '$t0'),
        (None, 'addiu', '$t1', '$t1', 1),
        (None, 'sw', '$t1', 0, '$t0'),
        (None, 'addiu', '$a0', '$zero', 1),
        (None, 'syscall',),
        (None, 'j', RET_VSYNC),
        (None, 'nop',),

        # ===== B 段：文本排版钩（画字前上传，每帧一次）=====
        ('TXT', 'lui', '$t0', COUNTER >> 16),
        (None, 'ori', '$t0', '$t0', COUNTER & 0xFFFF),
        (None, 'lw', '$t1', 0, '$t0'),      # 当前帧号
        (None, 'lw', '$t2', 8, '$t0'),      # 上次上传帧号
        (None, 'beq', '$t1', '$t2', 'SKIPT'),
        (None, 'nop',),
        # GPU 就绪？
        (None, 'lui', '$t6', 0x1F80),
        (None, 'ori', '$t6', '$t6', 0x1814),
        (None, 'lw', '$t5', 0, '$t6'),
        (None, 'nop',),
        (None, 'sll', '$t5', '$t5', 5),     # bit26 IDLE → bit31
        (None, 'bltz', '$t5', 'DOT'),
        (None, 'nop',),
        (None, 'j', 'SKIPT'),               # GPU 忙 → 本帧放弃，下帧再来
        (None, 'nop',),
    ] + upload_block('DOT') + [
        (None, 'sw', '$t1', 8, '$t0'),      # 记录：本帧已上传
        (None, 'lui', '$t0', COUNTER >> 16),
        (None, 'ori', '$t0', '$t0', COUNTER & 0xFFFF),
        (None, 'lw', '$t2', 4, '$t0'),
        (None, 'addiu', '$t2', '$t2', 1),
        (None, 'sw', '$t2', 4, '$t0'),
        # 重放被钩掉的 jal，再回到原地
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
    for want in (labels['SKIPT'], labels['DOT'], labels['LOOP'], UV_FUNC, RET_TEXT, RET_VSYNC):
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
        data[off:off + 128] = b'\x77' * 128      # 标记：每带最底行实线
    return bytes(data)


def main():
    spec = _util.spec_from_file_location('ps1sector', '99_公共/工具/31_PS1扇区校验.py')
    ps1 = _util.module_from_spec(spec)
    spec.loader.exec_module(ps1)

    words, labels = build_cave()
    verify(words, labels)
    cave = struct.pack('<%dI' % len(words), *words)
    hook_v = struct.pack('<2I', enc('j', CAVE_VA), 0)
    hook_t = struct.pack('<I', enc('j', labels['TXT']))

    font = build_font_data(BASE)
    payload = font + struct.pack('<I', MAGIC)

    hook_v_off = 0x800 + (HOOK_VSYNC - LINK)
    hook_t_off = 0x800 + (HOOK_TEXT - LINK)
    cave_off = 0x800 + (CAVE_VA - LINK)
    font_off = 0x800 + (FONT_VA - LINK)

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
            o_v = rd(hook_v_off, 8)
            o_t = rd(hook_t_off, 4)
            o_c = rd(cave_off, len(cave))
            o_f = rd(font_off, len(payload))
        assert o_v == bytes.fromhex('010004240c000000'), 'VSync 钩处不符: %s' % o_v.hex()
        assert o_t == bytes.fromhex('9ded030c'), '文本钩处不是 jal 0x800FB674: %s' % o_t.hex()
        assert not any(o_c), '代码洞非零'
        assert not any(o_f), '字模落点非零'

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
        secs |= write_exe(hook_v_off, hook_v)
        secs |= write_exe(hook_t_off, hook_t)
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
        ok = (rdex(hook_v_off, 8) == hook_v and rdex(hook_t_off, 4) == hook_t
              and rdex(cave_off, len(cave)) == cave and rdex(font_off, len(payload)) == payload)
        print('回读校验（VSync钩/文本钩/代码洞/字模）=', ok)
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

    import capstone
    md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    print('\n--- 代码洞 ---')
    for ins in md.disasm(cave, CAVE_VA):
        print('  %08x  %-8s %s' % (ins.address, ins.mnemonic, ins.op_str))


if __name__ == '__main__':
    main()
