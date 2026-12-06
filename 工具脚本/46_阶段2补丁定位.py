# -*- coding: utf-8 -*-
"""46_阶段2补丁定位.py v2 — RAM_OFF=2 修正; 反汇编解析器(①fe处理)与UV函数(②页2分支)
映射定案: RAM = blob[2:2+0x200000]; 执行代码基址 VA=0x800C1A60 (code偏移X → blob 0xC9A62+X)
"""
import struct, os, sys
import zstandard as zstd

SAV = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/人工数据/7.sav'
DBG = '03_洛克人8/_dbg'
RAM_OFF = 2
CODE0 = 0xC1260 + 0x800     # code[0] 在 blob 内偏移; VA = 0x80000000 + CODE0 + X
OLD_BASE = 0x800BC000       # 静态逆向旧假想基址; 真实VA = 旧VA + 0x5A60

d = open(SAV, 'rb').read()
pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
dctx = zstd.ZstdDecompressor()
rest = d[pos:]
obj = dctx.decompressobj()
obj.decompress(rest[:8 * 1024 * 1024])
obj2 = dctx.decompressobj()
blob = obj2.decompress(obj.unused_data[:32 * 1024 * 1024])
ram = blob[RAM_OFF:RAM_OFF + 0x200000]

exe = open('03_洛克人8/_dbg/mm8/SLPS_006.30', 'rb').read()
t_addr, t_size = struct.unpack_from('<II', exe, 0x18)

def rd_code(code_off, n):
    return ram[CODE0 + code_off: CODE0 + code_off + n]

def va(code_off):
    return 0x80000000 + CODE0 + code_off

from capstone import Cs, CS_ARCH_MIPS, CS_MODE_MIPS32
md = Cs(CS_ARCH_MIPS, CS_MODE_MIPS32)

def disasm(code_off, n, tag):
    print('\n==== %s (code=%#x 真实VA=%08x) ====' % (tag, code_off, va(code_off)))
    cnt = 0
    for ins in md.disasm(rd_code(code_off, n * 4), va(code_off)):
        print('  +%06x(%08x): %-8s %s' % (code_off + cnt * 4, ins.address, ins.mnemonic, ins.op_str))
        cnt += 1
        if cnt >= n:
            break

# 校验锚点
chk = struct.unpack_from('<I', ram, CODE0 + 0x43C08)[0]
print('锚点校验 @code 0x43c08: %08x (期望 2c6200fc)' % chk)

# ---- ① 解析器: 锚点 0x43C08 上下文 ----
disasm(0x43B60, 55, '① 解析器 (sltiu 0xfc 锚点附近)')

# ---- ② UV 函数: 旧VA 0x800fb674 → code 0x3F674 ----
disasm(0x3F620, 50, '② UV 函数(16px 公式)')
