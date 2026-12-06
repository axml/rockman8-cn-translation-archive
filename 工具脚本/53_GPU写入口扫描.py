#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
53_GPU写入口扫描.py —— 找出 exe 里所有写 GP0 端口 (0x1F801810) 的 store 指令

用途：字库上传不走 0x800D4F58（诊断2 实证：调用计数 0），
      改为从"谁在往 GP0 写命令"反向找上传者。
      GP0 传块命令 = 0xA0xxxxxx，是字库进 VRAM 的唯一途径之一（另一为 MDEC）。

用法：
  python 53_GPU写入口扫描.py                 只列候选点
  python 53_GPU写入口扫描.py --ctx 0x3B674   指定 code 偏移反汇编上下文
  python 53_GPU写入口扫描.py --hist          统计 GP0 命令高字节分布（静态估算）
"""
import struct
import sys

import capstone

EXE = '03_洛克人8/解包工作区/SLPS_006.30'
CODE0 = 0x800C1A60          # 运行时执行基址（code 偏移 0 = VA 0x800C1A60）
FILE_TEXT = 0x800           # exe 文件内 text 起点
GP0_ADDR = 0x1F801810


def load_exe():
    d = open(EXE, 'rb').read()
    # PS-X EXE 头：0x1C = t_size（text 段字节数）
    t_size = struct.unpack_from('<I', d, 0x1C)[0]
    t_addr = struct.unpack_from('<I', d, 0x18)[0]
    return d, t_addr, t_size


def code_to_file(off):
    return FILE_TEXT + off


def disasm_ctx(data, t_addr, off, before=10, after=26):
    md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    va0 = t_addr + max(0, off - before * 4)
    s = max(0, off - before * 4)
    raw = data[code_to_file(s): code_to_file(s) + (before + after) * 4]
    out = []
    for ins in md.disasm(raw, va0):
        mark = '  <<<' if ins.address == t_addr + off else ''
        co = ins.address - t_addr
        out.append('  %08x [%06x]  %-8s %s%s' % (ins.address, co, ins.mnemonic, ins.op_str, mark))
    return '\n'.join(out)


def scan(data, t_addr, t_size):
    """线性扫描，追踪 lui 0x1F80 基址，找写 0x1F801810 的 store"""
    md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    md.detail = True
    raw = data[code_to_file(0): code_to_file(t_size)]
    hits = []
    base = {}          # reg -> 已知常量地址
    for ins in md.disasm(raw, t_addr):
        m, ops = ins.mnemonic, ins.operands
        if m == 'lui' and len(ops) == 2:
            try:
                base[ops[0].reg] = (ops[1].imm & 0xFFFF) << 16
            except Exception:
                pass
            continue
        if m in ('addiu', 'ori', 'addi'):
            try:
                rs, rt, imm = ops[0].reg, ops[1].reg, ops[2].imm
                if rs in base:
                    base[rt] = (base[rs] + imm) & 0xFFFFFFFF if m != 'ori' else (base[rs] | (imm & 0xFFFF))
            except Exception:
                pass
            continue
        if m in ('sw', 'sh', 'sb'):
            try:
                disp = ops[1].mem.disp
                rb = ops[1].mem.base
                addr = None
                if rb in base:
                    addr = (base[rb] + disp) & 0xFFFFFFFF
                elif disp == 0x1810:
                    addr = GP0_ADDR
            except Exception:
                continue
            if addr == GP0_ADDR:
                hits.append((ins.address - t_addr, ins.address, ins.bytes.hex()))
        # 目标寄存器被覆盖则清除追踪
        try:
            if ops and ops[0].type == capstone.x86.X86_OP_REG:
                base.pop(ops[0].reg, None)
        except Exception:
            pass
    return hits


def main():
    data, t_addr, t_size = load_exe()
    print('exe text: VA %#x  长度 %#x (=%d 字节)  code 偏移范围 0 ~ %#x'
          % (t_addr, t_size, t_size, t_size))
    print('CODE0(运行基址) = %#x' % CODE0)
    print()

    if '--ctx' in sys.argv:
        off = int(sys.argv[sys.argv.index('--ctx') + 1], 0)
        print(disasm_ctx(data, t_addr, off))
        return

    hits = scan(data, t_addr, t_size)
    print('★ 写 GP0 (0x1F801810) 的点：共 %d 处' % len(hits))
    print('  %-10s %-12s %s' % ('code off', 'VA', 'bytes'))
    for off, va, hx in hits:
        print('  %-10s %08x    %s' % (hex(off), va, hx))
    print()
    print('提示：对某个点跑 --ctx 0x<off> 看上下文')


if __name__ == '__main__':
    main()
