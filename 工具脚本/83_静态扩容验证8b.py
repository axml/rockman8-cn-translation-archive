#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""83_静态扩容验证8b.py —— 8a 死机修复版：换常驻代码洞 + 防崩保险

★ 8a 死机根因（2026-11-06 存档 8a_1 实证）：
  crt0 入口 0x800C0B3C 第一条就是 BSS 清零循环：
      lui v0,0x800F / addiu v0,v0,0x5e0  → 起点 0x800F05E0
      lui v1,0x800F / addiu v1,v1,0x75b0 → 终点 0x800F75B0
      sw zero,(v0) 循环到终点
  → 8a 代码洞 0x800F6C60 正在这片 28KB 内，开机被清成 nop；
    UV 补丁 j 过去 = CPU 空转滑行 → 对话渲染死机。
  之前只查了 0x800C5B18 那个小清零循环（0x800F6CC4~0x800F74C4），漏了入口这个大的。
  ★ 教训（项目里已经踩过一次）：存档里「恒全零」不能证明「从未使用」，
    「每次开机被清零」与「从未写入」长得一模一样，必须查 crt0 清零范围。

★ 8b 新落点选取（实证）：
  1) 8a_1 存档全量比对 exe 与 RAM：0x800FB6DC / 0x80103D40 逐字节一致
     → text 段本身常驻，只是 0x800F 段是 BSS。
  2) 79 份历史存档交叉验证：0x800D8460 起 1028B 在所有场景恒全零。
  3) exe 静态搜索：无任何代码引用 0x800D84xx（lui 0x800D + 0x84xx 立即数 = 0 处，
     直接常量 = 0 处）；前面是 0x00C000C0 数据表尾部。
  4) 位于 crt0 清零区之外（0x800D8460 < 0x800F05E0）。

补丁（比 8a 更保守）：
  ① 0x80103D40 `ori s0,s3,0x100` —— ★回滚，保持原版不动。
     8a 改成 0x200 丢了 0x100 宽度标志位，语义风险未排除；本版只验证「UV 劫持」。
  ② 0x800FB6DC `sll v0,v0,4` → `j 0x800D8460`
     延迟槽 0x800FB6E0 `sb v0,0xc(a0)` 照旧执行（写一次旧 U，洞内覆盖）。
  ③ 代码洞 0x800D8460（14 条 = 56B）：原样重算 U/V，但 ★无条件 U += 0x10
     （错位探针）；每次调用计数器 0x800D84A0 ++（uncached 读写）。
  ④ ★防崩保险：洞后稀疏放 5 条 `j 0x800FB6F0 (jr ra)`。
     万一洞被抹成 nop，CPU 滑行会撞到安全返回 → 最坏「文字不变」，绝不再死机。

预期实机现象：
  · 游戏完全正常、不花版、不黑屏、不死机
  · **所有 16px 文字整体错开一列**（显示相邻字模）= 补丁生效
  · 文字完全没变化 = 洞没执行（看计数器判读）
  · 8px 半宽字符不受影响

用法: python 83_静态扩容验证8b.py [输出目录]
"""
import os
import shutil
import struct
import sys
import importlib.util as _u

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_静态扩容验证8b'
EXE_LBA, SEC, USER = 23, 2352, 24
LINK = 0x800C0000

PATCH_ORI_VA = 0x80103D40       # ★本版不改，仅断言其为原版
PATCH_UV_VA = 0x800FB6DC        # sll v0,v0,4（16px 路径入口）
CAVE_VA = 0x800D8460            # ★新洞：text 段内、清零区外、79 存档恒全零
COUNT_VA = 0x800D84A0           # 洞 +0x40，uncached 0xA00D84A0
RET_VA = 0x800FB6F0             # jr ra
BSS_CLR_LO, BSS_CLR_HI = 0x800F05E0, 0x800F75B0   # crt0 开机清零范围（实证）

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


def enc_j(target):
    return (0x02 << 26) | ((target >> 2) & 0x03FFFFFF)


def main():
    # ---- 原指令 / 落点安全性校验 ----
    ori0 = w32(PATCH_ORI_VA)
    assert ori0 == enc_ori(16, 19, 0x100), \
        '条目生成点非原版: 0x%08x' % ori0
    sll0 = w32(PATCH_UV_VA)
    assert sll0 == 0x00021100, 'UV 16px 路径首指令异常: 0x%08x' % sll0
    assert not (BSS_CLR_LO <= CAVE_VA < BSS_CLR_HI), \
        '★代码洞落在 crt0 开机清零区（8a 的死因）'
    assert not (BSS_CLR_LO <= COUNT_VA < BSS_CLR_HI), '计数器落在清零区'
    # 洞 + 防崩钉 + 计数器共 0x240B，全部必须在 exe 零区内
    cave0 = rd_exe(BASE, V2O(CAVE_VA), 0x288)
    assert cave0 == bytes(0x288), '代码洞/保险钉区不是全零，换落点'
    print('原指令 OK：ori=0x%08x（保持不动）  sll=0x%08x' % (ori0, sll0))
    print('落点 0x%08x 在 crt0 清零区 [0x%08x,0x%08x) 之外，且 exe 0x240B 全零'
          % (CAVE_VA, BSS_CLR_LO, BSS_CLR_HI))

    # ---- 复用原版指令字 ----
    W_ANDI_F = w32(0x800FB680)     # andi v0,a2,0xf
    W_SB_U = w32(0x800FB6E0)      # sb   v0,0xc(a0)
    W_ANDI_F0 = w32(0x800FB6E4)   # andi v0,a2,0xf0
    W_ADD_V = w32(0x800FB6E8)     # addiu v0,v0,0x20
    W_SB_V = w32(0x800FB6EC)      # sb   v0,0xd(a0)
    assert W_ANDI_F == 0x30C2000F and W_ANDI_F0 == 0x30C200F0
    assert W_SB_U == 0xA082000C and W_SB_V == 0xA082000D
    assert W_ADD_V == 0x24420020

    unc = 0xA0000000 | COUNT_VA
    assert unc == 0xA00D84A0
    cave = [
        enc_lui(8, 0xA00D),                       # lui  t0,0xA00D
        enc_ori(8, 8, COUNT_VA & 0xFFFF),         # ori  t0,t0,0x84A0  → 0xA00D84A0
        enc_lw(9, 0, 8),                          # lw   t1,0(t0)  (uncached)
        enc_addiu(9, 9, 1),                       # addiu t1,t1,1
        enc_sw(9, 0, 8),                          # sw   t1,0(t0)
        W_ANDI_F,                                 # andi v0,a2,0xf
        sll0,                                     # sll  v0,v0,4      U=(码&0xF)*16
        enc_addiu(2, 2, 0x10),                    # ★ U += 0x10（错位探针）
        W_SB_U,                                   # sb   v0,0xc(a0)   U
        W_ANDI_F0,                                # andi v0,a2,0xf0
        W_ADD_V,                                  # addiu v0,v0,0x20  V=(码&0xF0)+0x20
        W_SB_V,                                   # sb   v0,0xd(a0)   V
        enc_j(RET_VA),                            # j    0x800FB6F0 (jr ra)
        0,                                        # nop
    ]
    cave_bytes = struct.pack('<%dI' % len(cave), *cave)
    assert len(cave_bytes) == 0x38
    # 防崩钉：稀疏分布 0x80/0xC0/0x100/0x180/0x200，
    # 洞被抹成 nop 时 CPU 滑行到任一处都能安全返回 UV 调用者
    GUARD_OFFS = (0x80, 0xC0, 0x100, 0x180, 0x200)
    guard = bytearray(0x208)
    for off in GUARD_OFFS:
        struct.pack_into('<2I', guard, off - 0x80, enc_j(RET_VA), 0)
    cave_full = cave_bytes + bytes(0x80 - len(cave_bytes)) + bytes(guard)
    assert len(cave_full) == 0x288
    assert len(cave_full) <= len(cave0), '洞+保险钉超出 exe 零区'

    # ---- capstone 复核 ----
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_MIPS,
                     capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    ins = list(md.disasm(cave_bytes, CAVE_VA))
    assert len(ins) == len(cave), '代码洞反汇编中断（编码错误）'
    print('== 代码洞 %d 条指令全部可反汇编 ==' % len(ins))
    for x in ins:
        print('  0x%08x  %-8s %s' % (x.address, x.mnemonic, x.op_str))

    # ---- 合成 ----
    patches = [
        (V2O(PATCH_UV_VA), struct.pack('<I', enc_j(CAVE_VA))),
        (V2O(CAVE_VA), cave_full),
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
    assert rd_exe(out_t1, V2O(PATCH_ORI_VA), 4) == struct.pack('<I', enc_ori(16, 19, 0x100))
    assert rd_exe(out_t1, V2O(PATCH_UV_VA), 4) == struct.pack('<I', enc_j(CAVE_VA))
    assert rd_exe(out_t1, V2O(CAVE_VA), len(cave_full)) == cave_full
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
    print('计数器 VA 0x%08x（uncached 0x%08x）' % (COUNT_VA, unc))


if __name__ == '__main__':
    main()
