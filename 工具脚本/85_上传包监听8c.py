#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""85_上传包监听8c.py —— 补 7v 盲区：监听第二个上传实现 0x800D34F8

★ 为什么做这一版：
  7v 判死 Plan C 的依据是「LoadImage 0x800D53E4 从不碰字库页」。但 exe 里
  还有 **另一份独立上传实现 0x800D34F8**：
      lh v1,4(a1) / lh v0,6(a1)      ← a1 = RECT{x,y,w,h}
      mult w*h → /2 + 4 得包长 → sw v0,4(a0)
      lui v0,0xA000 → sw 0xA0000000,8(a0)   ← GP0 CPU→VRAM 命令
      lw v0,(a1)  → sw v0,0xC(a0)          ← xy
      lw v0,4(a1) → sw v0,0x10(a0)         ← wh
  它把「上传显存」打包成 GPU 命令包交给绘图链表，**不走 LoadImage**。
  7v 的监听器只挂在 0x800D53E4，等于从没看过这条通道。字库很可能走这里。

★ 8b 实证给出的干净落点：0x800D8464（0x800D8460 首字会被游戏写 0，跳过）。
   本版从 试验0v7 基础镜像生成，不含 8b 的 UV 补丁 → 文字应完全正常。

补丁：
  ① 0x800D34F8 `lh v1,4(a1)` → `j 0x800D8464`
     延迟槽 0x800D34FC `lh v0,6(a1)` 照常执行；洞内重放首条后 `j 0x800D3500`
  ② 代码洞 0x800D8464（21 条）：把每次调用的
     {RECT指针, x|y, w|h, ra调用者} 记入 32 槽（**写满即止**，保住开机首批）
  ③ 记录区 head=0x800D8500、槽=0x800D8520（32×16B=512B，均在 exe 零区内）

预期：游戏完全正常、文字无任何变化（本版不改 U/V、不写显存、不碰 DMA）。
      用户只需开机推进到对话页存一份档。

用法: python 85_上传包监听8c.py [输出目录]
"""
import os
import shutil
import struct
import sys
import importlib.util as _u

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_上传包监听8c'
EXE_LBA, SEC, USER = 23, 2352, 24
LINK = 0x800C0000

HOOK_VA = 0x800D34F8          # 上传包构造函数首条
RET_VA = 0x800D3500           # 洞返回点（跳过已被延迟槽执行的 0x800D34FC）
CAVE_VA = 0x800D8464          # ★8b 实证首字 0x800D8460 会被写 0，从 +4 起
HEAD_VA = 0x800D8500
SLOT_VA = 0x800D8520
NSLOT = 32
ZERO_END = 0x800D8864         # 1028B 零区终点（8b 实证）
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


def w32(va):
    return struct.unpack('<I', rd_exe(BASE, V2O(va), 4))[0]


def enc_j(t):
    return (0x02 << 26) | ((t >> 2) & 0x03FFFFFF)


def enc_i(op, rs, rt, imm):
    return (op << 26) | (rs << 21) | (rt << 16) | (imm & 0xFFFF)


def enc_r(rs, rt, rd, shamt, funct):
    return (rs << 21) | (rt << 16) | (rd << 11) | (shamt << 6) | funct


def main():
    lh0 = w32(HOOK_VA)
    assert lh0 == enc_i(0x21, 5, 3, 4), \
        '钩点首指令异常: 0x%08x（期望 lh v1,4(a1)）' % lh0
    assert not (BSS_LO <= CAVE_VA < BSS_HI), '代码洞落在 crt0 清零区'
    assert SLOT_VA + NSLOT * 16 <= ZERO_END, '记录槽越过 exe 零区'
    cave0 = rd_exe(BASE, V2O(CAVE_VA), (ZERO_END - CAVE_VA))
    assert cave0 == bytes(len(cave0)), '代码洞/记录区不是全零'
    print('钩点 OK: 0x%08x = 0x%08x；零区 %d B 全零' %
          (HOOK_VA, lh0, len(cave0)))

    # 寄存器：a0=$4 包, a1=$5 RECT, ra=$31, v1=$3, t0=$8,t1=$9,t2=$10,t3=$11
    cave = [
        lh0,                                      # 0  重放 lh v1,4(a1)
        enc_i(0x0F, 0, 8, 0x800D),               # 1  lui  t0,0x800D
        enc_i(0x0D, 8, 8, HEAD_VA & 0xFFFF),     # 2  ori  t0,t0,0x8500
        enc_i(0x23, 8, 9, 0),                    # 3  lw   t1,0(t0)  head
        enc_i(0x0B, 9, 10, NSLOT),               # 4  sltiu t2,t1,32
        enc_i(0x04, 10, 0, 13),                  # 5  beqz t2,DONE(+13)
        0,                                        # 6  nop
        enc_i(0x09, 9, 10, 1),                   # 7  addiu t2,t1,1
        enc_i(0x2B, 8, 10, 0),                   # 8  sw   t2,0(t0)  head++
        enc_r(0, 9, 10, 4, 0),                   # 9  sll  t2,t1,4
        enc_i(0x0F, 0, 11, 0x800D),              # 10 lui  t3,0x800D
        enc_i(0x0D, 11, 11, SLOT_VA & 0xFFFF),   # 11 ori  t3,t3,0x8520
        enc_r(10, 11, 10, 0, 0x21),              # 12 addu t2,t2,t3
        enc_i(0x2B, 10, 5, 0),                   # 13 sw   a1,0(t2)  RECT 指针
        enc_i(0x23, 5, 11, 0),                   # 14 lw   t3,0(a1)
        enc_i(0x2B, 10, 11, 4),                  # 15 sw   t3,4(t2)   x|y
        enc_i(0x23, 5, 11, 4),                   # 16 lw   t3,4(a1)
        enc_i(0x2B, 10, 11, 8),                  # 17 sw   t3,8(t2)   w|h
        enc_i(0x2B, 10, 31, 12),                 # 18 sw   ra,12(t2)  调用者
        enc_j(RET_VA),                            # 19 DONE: j 0x800D3500
        0,                                        # 20 nop
    ]
    cave_bytes = struct.pack('<%dI' % len(cave), *cave)
    assert len(cave) == 21

    import capstone
    md = capstone.Cs(capstone.CS_ARCH_MIPS,
                     capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    ins = list(md.disasm(cave_bytes, CAVE_VA))
    assert len(ins) == len(cave), '代码洞反汇编中断'
    print('== 代码洞 %d 条指令全部可反汇编 ==' % len(ins))
    for x in ins:
        print('  0x%08x  %-8s %s' % (x.address, x.mnemonic, x.op_str))

    patches = [
        (V2O(HOOK_VA), struct.pack('<I', enc_j(CAVE_VA))),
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

    assert rd_exe(out_t1, V2O(HOOK_VA), 4) == struct.pack('<I', enc_j(CAVE_VA))
    assert rd_exe(out_t1, V2O(CAVE_VA), len(cave_bytes)) == cave_bytes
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
    print('head 0x%08x / 槽 0x%08x ×%d' % (HEAD_VA, SLOT_VA, NSLOT))


if __name__ == '__main__':
    main()
