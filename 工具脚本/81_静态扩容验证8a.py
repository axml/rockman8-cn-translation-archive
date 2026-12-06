#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""81_静态扩容验证8a.py —— 验证「UV 重算 + 条目高字节做页2 标记」是否真实可用

背景（2026-11-06 静态定案）：
  · 7v 实证 PsyQ LoadImage 从不碰字库页 → 运行时 PIO / 寄生上传全判死
  · 方向改回静态：改光盘字库数据 + 修补 UV 索引，让新字格可被检索
  · 本镜像 **不写显存、不传数据、不动绘图 DMA**，零花版风险

★ VA 口径重大纠错：
  PSX EXE 头 t_addr=0x800C0000, pc0=0x800C0B3C → 真实 VA = 静态文件 VA
  字库扩容设计.md 附录 C/D 全部按 0x800C1A60 基标注，**整体偏 +0x1A60**：
    解析器条目生成点  文档 0x801057A0 → 真实 0x80103D40
    UV 换算块入口      文档 0x800FD0D4 → 真实 0x800FB674
    16px 路径补丁点    文档 0x800FD13C → 真实 0x800FB6DC

补丁（两处 + 一个 exe 内代码洞，无需搬运器）：
  ① 0x80103D40  `ori s0,s3,0x100` → `ori s0,s3,0x200`
     分支延迟槽；翻转标志=1 的 16px 字符条目高字节变 0x02（页2 标记）
  ② 0x800FB6DC  `sll v0,v0,4` → `j 0x800F6C60`（延迟槽原 sb 会先写一次错误 U，洞内覆盖）
  ③ 代码洞 0x800F6C60（exe 零区，在 BSS 清零区 0x800F6CC4 之前，安全）：
     重算 U/V；若 a1==0x0200 则 U += 0x10（★错位探针）；
     每次调用对 uncached 计数器 0x800F6C90 ++（存档可取证）

预期实机现象：
  · 游戏完全正常、不花版、不黑屏
  · **所有 16px 文字整体错开一列**（显示为相邻字模）——这就是补丁生效的证据
  · 文字完全没变化 = 补丁未生效（点错 / 洞没执行），需回查
  · 8px 半宽字符不受影响

用法: python 81_静态扩容验证8a.py [输出目录]
"""
import os
import shutil
import struct
import sys
import importlib.util as _u

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_静态扩容验证8a'
EXE_LBA, SEC, USER = 23, 2352, 24
LINK = 0x800C0000

PATCH_ORI_VA = 0x80103D40       # ori s0,s3,0x100（分支延迟槽）
PATCH_UV_VA = 0x800FB6DC        # sll v0,v0,4（16px 路径入口）
CAVE_VA = 0x800F6C60            # exe 零区（BSS 清零起点 0x800F6CC4 之前）
# ★计数器必须放在 16 条代码洞（CAVE_VA..+0x3C）之后；0x800F6C90 会踩到
#   第 13 条 addiu 指令，运行时自增会把自己的代码写坏 → 移到 +0x40
COUNT_VA = 0x800F6CA0           # uncached 计数器（距 BSS 清零起点尚有 0x24B）
RET_VA = 0x800FB6F0            # jr ra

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


def w32(va):
    return struct.unpack('<I', rd_exe(BASE, V2O(va), 4))[0]


def enc_ori(rt, rs, imm):
    return (0x0D << 26) | (rs << 21) | (rt << 16) | (imm & 0xFFFF)


def enc_addiu(rt, rs, imm):
    return (0x09 << 26) | (rs << 21) | (rt << 16) | (imm & 0xFFFF)


def enc_lui(rt, imm):
    return (0x0F << 26) | (rt << 16) | (imm & 0xFFFF)


def enc_lw(rt, off, rs):
    return (0x23 << 26) | (rs << 21) | (rt << 16) | (off & 0xFFFF)


def enc_sw(rt, off, rs):
    return (0x2B << 26) | (rs << 21) | (rt << 16) | (off & 0xFFFF)


def enc_bne(rs, rt, off):
    return (0x05 << 26) | (rs << 21) | (rt << 16) | (off & 0xFFFF)


def enc_j(target):
    return (0x02 << 26) | ((target >> 2) & 0x03FFFFFF)


def main():
    # ---- 原指令校验 ----
    ori0 = w32(PATCH_ORI_VA)
    assert ori0 == enc_ori(16, 19, 0x100), \
        '解析器条目生成点异常: 0x%08x (期望 0x%08x)' % (ori0, enc_ori(16, 19, 0x100))
    sll0 = w32(PATCH_UV_VA)
    assert sll0 == 0x00021100, 'UV 16px 路径首指令异常: 0x%08x' % sll0
    # 代码洞区必须全零且不被 BSS 清零覆盖
    cave0 = rd_exe(BASE, V2O(CAVE_VA), 0x44)
    assert cave0 == bytes(0x44), 'exe 零区不是全零，换落点'
    assert CAVE_VA + 0x40 < 0x800F6CC4, '代码洞越过 BSS 清零起点'
    assert CAVE_VA + 0x40 <= COUNT_VA < 0x800F6CC4, '计数器与代码洞重叠或越界'
    print('原指令 OK：ori=0x%08x  sll=0x%08x  exe零区 64B 全零' % (ori0, sll0))

    # ---- 复用原版指令字，避免手算 sb/andi 编码 ----
    W_ANDI_F = w32(0x800FB680)     # andi v0,a2,0xf   （延迟槽，两条路径共用）
    W_SB_U = w32(0x800FB6E0)      # sb   v0,0xc(a0)
    W_ANDI_F0 = w32(0x800FB6E4)   # andi v0,a2,0xf0
    W_ADD_V = w32(0x800FB6E8)     # addiu v0,v0,0x20
    W_SB_V = w32(0x800FB6EC)      # sb   v0,0xd(a0)
    assert W_ANDI_F == 0x30C2000F and W_ANDI_F0 == 0x30C200F0, 'andi 原字异常'
    assert W_SB_U == 0xA082000C and W_SB_V == 0xA082000D, 'sb 原字异常'
    assert W_ADD_V == 0x24420020, 'addiu 原字异常'

    # ---- 代码洞 ----
    # 寄存器约定（UV 函数入口）：a0=SPRT图元, a1=条目高字节, a2=码, v0 可自由使用
    # t0/t1 是 caller-saved，本洞直接 j 回 jr ra，破坏无碍
    unc_hi = 0xA0000000 | COUNT_VA
    assert (unc_hi >> 16) == 0xA00F and (unc_hi & 0xFFFF) == (COUNT_VA & 0xFFFF)
    cave = [
        enc_lui(8, unc_hi >> 16),                     # lui  t0,0xA00F
        enc_lw(9, COUNT_VA & 0xFFFF, 8),              # lw   t1,0x6C90(t0)  (uncached)
        enc_addiu(9, 9, 1),                           # addiu t1,t1,1
        enc_sw(9, COUNT_VA & 0xFFFF, 8),              # sw   t1,0x6C90(t0)
        W_ANDI_F,                                     # andi v0,a2,0xf
        sll0,                                         # sll  v0,v0,4      U=(码&0xF)*16
        enc_ori(1, 0, 0x0200),                        # ori  at,zero,0x0200
        enc_bne(5, 1, 2),                             # bne  a1,at,+2 → 跳到 W_SB_U
        0,                                            # nop（延迟槽）
        enc_addiu(2, 2, 0x10),                        # ★页2 标记 → U += 0x10（错位探针）
        W_SB_U,                                       # sb   v0,0xc(a0)   U
        W_ANDI_F0,                                    # andi v0,a2,0xf0
        W_ADD_V,                                      # addiu v0,v0,0x20  V=(码&0xF0)+0x20
        W_SB_V,                                       # sb   v0,0xd(a0)   V
        enc_j(RET_VA),                                # j    0x800FB6F0 (jr ra)
        0,                                            # nop
    ]
    cave_bytes = struct.pack('<%dI' % len(cave), *cave)
    assert len(cave_bytes) == 0x40

    # ---- capstone 复核 ----
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    ins = list(md.disasm(cave_bytes, CAVE_VA))
    assert len(ins) == len(cave), '代码洞反汇编中断（编码错误）'
    print('== 代码洞 %d 条指令全部可反汇编 ==' % len(ins))
    for x in ins:
        print('  0x%08x  %-8s %s' % (x.address, x.mnemonic, x.op_str))

    # ---- 合成 ----
    patches = [
        (V2O(PATCH_ORI_VA), struct.pack('<I', enc_ori(16, 19, 0x200))),
        (V2O(PATCH_UV_VA), struct.pack('<I', enc_j(CAVE_VA))),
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

    # ---- 终检 ----
    assert rd_exe(out_t1, V2O(PATCH_ORI_VA), 4) == struct.pack('<I', enc_ori(16, 19, 0x200))
    assert rd_exe(out_t1, V2O(PATCH_UV_VA), 4) == struct.pack('<I', enc_j(CAVE_VA))
    assert rd_exe(out_t1, V2O(CAVE_VA), 0x40) == cave_bytes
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
    with open(os.path.join(OUT_DIR, 'Rockman 8 (CN).cue'), 'w', encoding='ascii', newline='\r\n') as f:
        f.write(cue)
    print('输出目录: %s' % OUT_DIR)
    print('计数器 VA 0x%08x（uncached 0x%08x）' % (COUNT_VA, unc_hi))


if __name__ == '__main__':
    main()
