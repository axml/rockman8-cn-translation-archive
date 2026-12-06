#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""89_LoadImage全量监听8e.py —— 8d 死机修复版：补齐 MIPS I 延迟槽

★ 8d 实测（8d_1.sav）：开机动画 1~2 秒画面卡死、BGM 继续、无法操作。
  88 号判读暴露根因：
    · total=11 但首批槽写满 96 条 → 计数与槽索引错乱
    · 槽[0] = 0xA00D9300 / 0xA00D9100 —— 正是记录槽自己的基址，不是 RECT
  → **MIPS R3000A load delay slot**：`lw` 结果在紧接的下一条指令还不可见，
    所以 `lw t3,0(a0)` 后紧跟 `sw t3,0(t2)` 写出去的是 t3 的旧值（槽基址）；
    `sltiu` 后紧跟 `beq` 同样踩了 ALU→分支延迟。
    计数错乱使 `sll` 算出越界偏移，`sw` 写飞踩坏 GPU 命令链表 → 画面冻结
    而 SPU 音频独立继续。79 号 POC 的汇编 DSL 当年每条 load 后都手动插 nop，
    8d 手写洞代码时漏掉这条铁律。

★ 本版修法：
  ① 所有 `lw` 后补 1 条 nop；所有 `sltiu/andi/srl → beq` 之间补 1 条 nop；
     每条 `beq` 自带 1 条 nop 作 delay slot
  ② 改用**标签 + 自动重算分支偏移**的小汇编器，不再硬编码 index
     （8d 曾因硬编码把洞尾返回跳转连带删掉，8a 死机同款）
  ③ 保留 kseg1 非缓存记录、无过滤、首批 96 槽 + 字库页 32 槽、防崩钉
  ④ 复用 88 号读取器（钩点与记录区布局不变）

以下为 8d 原始背景（仍然有效）：

背景（8c 实测 head=0 后的离线取证）：
  · 8c 挂 0x800D34F8（第二上传包构造函数）→ head=0，该点开机到对话页
    从未被调用；钩点 j / 洞内 21 条 / 防线在 RAM 里逐字节完好。
    ★但 8c 的记录区用的是带缓存的 0x800Dxxxx（kseg0），而 79 号 POC 系列
     一律用 0xA00Dxxxx（kseg1 非缓存）写记录。若模拟器 D-cache 未写回主存，
     存档里就会看到「记录区全零」= 假阴性。→ 8c 的 head=0 结论降级为待复核，
     本版所有记录写入一律改 kseg1，杜绝同一坑。
  · 但 7v 判死 LoadImage 时，BIGF 段有一道前置过滤：a1>>16==0x8006
    的调用被整段 j 到 NOBIG，**连字库页命中槽一起跳过**。而早期诊断笔记
    记载"打开对话时 LoadImage 调用 +1，怀疑就是字库上传"。→ 7v 的
    "字库页命中 0" 不是决定性证据，必须无过滤重测。
  · static8e/8f 从 8c_1 存档实证（决定性）：
      光盘 COMNCHAR 字库 224 行 × 128B 与 VRAM (x=0, y=32+r) 逐字节
      完全一致，224 行连续无断点 → 上传矩形就是 (0,32,w=0x40,h=0xE0)，
      数据 0x7000 B。
      VRAM 唯一空闲 = x_byte 768~1151(半字384~575) × y0..255 = 98304 B 全零。
      RAM 里无字库副本、无 (0,32,*,*) RECT 残留；exe 静态无 RECT 常量
      → RECT 运行时构造，数据源用完即弃。

本版做的事（零副作用：不写显存、不碰 GP0/GP1、不阻塞、不改 a0/a1/ra）：
  ① 钩 LoadImage 入口 0x800D53E4：j CAVE + nop 覆盖前两条，洞内重放
     addiu sp,sp,-0x40 / sw s1,0x24(sp) 后 j 0x800D53EC
  ② **无任何数据源过滤**，记录开机首批 96 次调用的 {x|y, w|h, src, ra}
  ③ 独立"字库页槽"32 条：只记 x<256 且 y<300 的调用，写满即止
     （不受首批刷屏影响；7v 的 M 节就是被前置过滤误杀的）
  ④ 总调用计数
  ⑤ ★所有记录读写走 kseg1 非缓存镜像（0xA00D9000 等），CPU 写直达物理 RAM，
     保证 DuckStation 即时存档能看到；读取器仍按物理偏移 0x800D9000 读。

记录区 0x800D9000 起 2560B 连续零区（8c_1 存档实证 exe 全零 + RAM 全零、
     在 crt0 清零区 0x800F05E0~0x800F75B0 之外）：
  +0x0000 total / +4 first_head / +8 font_head / +0xC 保留
  +0x0100 字库页槽 32×16B
  +0x0300 首批槽 96×16B  → 结束 0x800D9900

预期：游戏完全正常、文字无任何变化。用户开机推进到对话页存一份档。

用法: python 89_LoadImage全量监听8e.py [输出目录]
判读: python 88_LoadImage全量监听8d读取.py <存档.sav>
"""
import os
import shutil
import struct
import sys
import importlib.util as _u

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_LoadImage全量监听8e'
EXE_LBA, SEC, USER = 23, 2352, 24
LINK = 0x800C0000

HOOK_VA = 0x800D53E4          # LoadImage 入口
RET_VA = 0x800D53EC           # 重放两条后回到这里
CAVE_VA = 0x800D8464          # 8b 实证：+0 会被写 0，从 +4 起
REC_VA = 0x800D9000           # 2560B 连续零区
FONT_SLOT = REC_VA + 0x100    # 32 槽
FIRST_SLOT = REC_VA + 0x300   # 96 槽
NFONT, NFIRST = 32, 96
ZERO_END = REC_VA + 0xA00
BSS_LO, BSS_HI = 0x800F05E0, 0x800F75B0

V2O = lambda va: 0x800 + (va - LINK)


def rd_exe(path, off, n):
    f = open(path, 'rb')
    buf = bytearray()
    while len(buf) < n:
        s, wi = EXE_LBA + off // 2048, off % 2048
        take = min(n - len(buf), 2048 - wi)
        f.seek(s * SEC + USER + wi)
        buf += f.read(take)
        off += take
    f.close()
    return bytes(buf)


def enc_j(t):
    return (0x02 << 26) | ((t >> 2) & 0x03FFFFFF)


def enc_i(op, rs, rt, imm):
    return (op << 26) | (rs << 21) | (rt << 16) | (imm & 0xFFFF)


def enc_r(rs, rt, rd, shamt, funct):
    return (rs << 21) | (rt << 16) | (rd << 11) | (shamt << 6) | funct


# 寄存器约定：a0=$4(RECT*), a1=$5(src*), ra=$31
# 洞内只用 t0=$8 t1=$9 t2=$10 t3=$11 t4=$12 t5=$13，绝不碰 s*/v*/a*/ra/sp
T0, T1, T2, T3, T4, T5 = 8, 9, 10, 11, 12, 13


def build_cave():
    """★8e：标签汇编器 + 显式补齐所有 MIPS I 延迟槽。

    R3000A 铁律（8d 死机根因）：
      · load delay：lw 结果在紧接的下一条指令不可见 → lw 后必须 nop
      · ALU→branch：sltiu/andi/srl 结果紧跟 beq 需 nop
      · branch 自带 1 条 delay slot nop
    79 号 POC 的 DSL 当年就是这么手插 nop 的。
    """
    c = []
    labels = {}
    fixups = []          # (idx, rs, label)

    def I(op, rs, rt, imm):
        c.append(enc_i(op, rs, rt, imm))

    def R(rs, rt, rd, shamt, funct):
        c.append(enc_r(rs, rt, rd, shamt, funct))

    def J(t):
        c.append(enc_j(t))

    def N():
        c.append(0)

    def LW(rt, off, base):
        """lw + nop：load delay slot 保险"""
        I(0x23, base, rt, off)
        N()

    def SW(rt, off, base):
        I(0x2B, base, rt, off)

    def BR(rs, label):
        """beqz + 自带 delay slot nop；调用方须在前一条 ALU 后已插 N()"""
        idx = len(c)
        c.append(0)
        fixups.append((idx, rs, label))
        N()

    def L(name):
        assert name not in labels, '标签重复 %s' % name
        labels[name] = len(c)

    # ---- 重放被覆盖的两条原指令 ----
    I(0x09, 29, 29, 0xFFC0)       # addiu sp,sp,-0x40
    c.append(0xAFB10024)           # sw s1,0x24(sp)
    # BASE = 0xA00D9000（kseg1 非缓存，写直达主存，存档可见）
    I(0x0F, 0, T0, 0xA00D)
    I(0x0D, T0, T0, REC_VA & 0xFFFF)

    # total++
    LW(T1, 0, T0)                 # lw t1,0(t0) + nop
    I(0x09, T1, T2, 1)            # addiu t2,t1,1
    SW(T2, 0, T0)

    # ---- 首批 96 槽（无过滤）----
    LW(T1, 4, T0)                 # first_head + nop
    I(0x0B, T1, T2, NFIRST)       # sltiu t2,t1,96
    N()                            # ★ALU→branch
    BR(T2, 'FIRST_DONE')
    I(0x09, T1, T2, 1)            # t1=first_head 此刻已可见
    SW(T2, 4, T0)
    R(0, T1, T2, 4, 0)            # sll t2,t1,4
    I(0x0F, 0, T3, 0xA00D)
    I(0x0D, T3, T3, FIRST_SLOT & 0xFFFF)
    R(T2, T3, T2, 0, 0x21)        # t2 = 槽地址
    LW(T3, 0, 4)                  # lw t3,0(a0) x|y + nop
    SW(T3, 0, T2)
    LW(T3, 4, 4)                  # lw t3,4(a0) w|h + nop
    SW(T3, 4, T2)
    SW(5, 8, T2)                  # sw a1,8(t2)  src
    SW(31, 12, T2)                # sw ra,12(t2) 调用者
    L('FIRST_DONE')

    # ---- 字库页槽：x<256 && y<300 ----
    LW(T1, 0, 4)                  # lw t1,0(a0) x|y + nop
    I(0x0C, T1, T2, 0xFFFF)       # andi t2,t1,0xFFFF  x
    I(0x0B, T2, T3, 256)          # sltiu t3,t2,256
    N()                            # ★ALU→branch
    BR(T3, 'DONE')
    R(0, T1, T2, 16, 0x02)        # srl t2,t1,16  y
    I(0x0B, T2, T3, 300)          # sltiu t3,t2,300
    N()                            # ★ALU→branch
    BR(T3, 'DONE')
    LW(T1, 8, T0)                 # font_head + nop
    I(0x0B, T1, T2, NFONT)        # sltiu t2,t1,32
    N()                            # ★ALU→branch
    BR(T2, 'DONE')
    I(0x09, T1, T2, 1)
    SW(T2, 8, T0)
    R(0, T1, T2, 4, 0)
    I(0x0F, 0, T3, 0xA00D)
    I(0x0D, T3, T3, FONT_SLOT & 0xFFFF)
    R(T2, T3, T2, 0, 0x21)
    LW(T3, 0, 4)                  # + nop
    SW(T3, 0, T2)
    LW(T3, 4, 4)                  # + nop
    SW(T3, 4, T2)
    SW(5, 8, T2)
    SW(31, 12, T2)
    L('DONE')

    # ---- 洞尾返回 + 防崩钉（8a 死机同款保险）----
    J(RET_VA)
    N()
    for _ in range(4):
        J(RET_VA)
        N()

    # ---- 解析分支偏移（不再硬编码 index）----
    for idx, rs, label in fixups:
        assert label in labels, '未定义标签 %s' % label
        off = labels[label] - (idx + 1)
        assert -32768 <= off <= 32767, '分支偏移溢出'
        c[idx] = enc_i(0x04, rs, 0, off)
        t = CAVE_VA + labels[label] * 4
        assert CAVE_VA <= t < CAVE_VA + len(c) * 4, \
            '分支目标飞出洞: 0x%08x' % t
        assert (t - CAVE_VA) % 4 == 0, '分支未对齐'
    return c


def main():
    orig = rd_exe(BASE, V2O(HOOK_VA), 8)
    assert struct.unpack('<2I', orig) == (0x27BDFFC0, 0xAFB10024), \
        'LoadImage 入口不是预期两条: %s' % orig.hex()
    assert not (BSS_LO <= CAVE_VA < BSS_HI), '代码洞落在 crt0 清零区'
    assert FIRST_SLOT + NFIRST * 16 <= ZERO_END, '首批槽越过零区'
    assert FONT_SLOT + NFONT * 16 <= FIRST_SLOT, '字库槽与首批槽重叠'
    cave0 = rd_exe(BASE, V2O(CAVE_VA), 0x400)
    assert cave0 == bytes(0x400), '代码洞不是全零'
    rec0 = rd_exe(BASE, V2O(REC_VA), ZERO_END - REC_VA)
    assert rec0 == bytes(len(rec0)), '记录区不是全零'
    print('入口/零区校验通过：代码洞 %dB 全零，记录区 %dB 全零' %
          (len(cave0), len(rec0)))

    cave = build_cave()
    cave_bytes = struct.pack('<%dI' % len(cave), *cave)
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_MIPS,
                     capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    ins = list(md.disasm(cave_bytes, CAVE_VA))
    assert len(ins) == len(cave), '代码洞反汇编中断 (%d/%d)' % (len(ins), len(cave))
    print('== 代码洞 %d 条指令全部可反汇编 ==' % len(ins))
    # ★capstone 会把 beq $tX,$zero 显示成 beqz；旧版只认 'beq'/'bne'
    #   导致这 4 条分支从未被校验过。改为从 op_str 末尾提取 0x 目标地址，
    #   对所有 b*/j 一律生效。
    import re
    for x in ins:
        ms = re.findall(r'0x[0-9a-fA-F]+', x.op_str)
        t = int(ms[-1], 16) if ms else None
        extra = ''
        if t is not None and x.mnemonic.startswith('b'):
            extra = '   → %+d 条' % ((t - x.address - 4) // 4)
        print('  0x%08x  %-8s %s%s' % (x.address, x.mnemonic, x.op_str, extra))
        assert t is not None or not x.mnemonic.startswith(('b', 'j')), \
            '分支缺目标地址: 0x%08x %s' % (x.address, x.op_str)
        if t is not None and x.mnemonic.startswith('b'):
            assert CAVE_VA <= t < CAVE_VA + len(cave_bytes), \
                '分支飞出洞: 0x%08x @ 0x%08x' % (t, x.address)
            assert (t - CAVE_VA) % 4 == 0, '分支未对齐: 0x%08x' % t

    patches = [
        (V2O(HOOK_VA), struct.pack('<2I', enc_j(CAVE_VA), 0)),
        (V2O(CAVE_VA), cave_bytes),
    ]
    os.makedirs(OUT_DIR, exist_ok=True)
    out_t1 = os.path.join(OUT_DIR, 'Rockman 8 (CN) (Track 1).bin')
    shutil.copyfile(BASE, out_t1)
    spec = _u.spec_from_file_location('ps1', '99_公共/工具/31_PS1扇区校验.py')
    ps1 = _u.module_from_spec(spec)
    spec.loader.exec_module(ps1)
    with open(out_t1, 'r+b') as out:
        def wr(off, data):
            pos, buf = off, data
            while buf:
                s, wi = EXE_LBA + pos // 2048, pos % 2048
                take = min(len(buf), 2048 - wi)
                out.seek(s * SEC + USER + wi)
                out.write(buf[:take])
                pos += take
                buf = buf[take:]
        for off, data in patches:
            wr(off, data)
        secset = set()
        for off, data in patches:
            secset.update(range(EXE_LBA + off // 2048,
                                EXE_LBA + (off + len(data) - 1) // 2048 + 1))
        for s in sorted(secset):
            out.seek(s * SEC)
            sb = bytearray(out.read(SEC))
            assert sb[15] == 2 and not (sb[18] & 0x20), 'LBA%d 非 Form1!' % s
            ps1.fix_sector(sb)
            out.seek(s * SEC)
            out.write(bytes(sb))
        print('EDC/ECC 重算 %d 扇区: %s' % (len(secset), sorted(secset)))

    assert rd_exe(out_t1, V2O(HOOK_VA), 8) == struct.pack('<2I', enc_j(CAVE_VA), 0)
    assert rd_exe(out_t1, V2O(CAVE_VA), len(cave_bytes)) == cave_bytes
    assert rd_exe(out_t1, V2O(REC_VA), ZERO_END - REC_VA) == bytes(ZERO_END - REC_VA)
    with open(out_t1, 'rb') as f:
        for s in sorted(secset):
            f.seek(s * SEC)
            sb = f.read(SEC)
            chk = bytearray(sb)
            ps1.fix_sector(chk)
            assert bytes(chk) == sb, 'LBA%d EDC 终检不符' % s
    print('回读校验 + EDC 终检通过')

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
    with open(os.path.join(OUT_DIR, 'Rockman 8 (CN).cue'), 'w',
              encoding='ascii', newline='\r\n') as f:
        f.write(cue)
    print('输出目录: %s' % OUT_DIR)


if __name__ == '__main__':
    main()
