# -*- coding: utf-8 -*-
"""
47_UV函数定位.py —— 阶段2 ②：定位字符码 → 纹理 UV 的换算函数

背景（已知明确）：
  字体页在 VRAM (x=0, y=0x20)，4bpp，码 i → 格 i//16 行 i%16
  U = (code & 0x0F) * 16
  V = (code >> 4) * 16 + 0x20

做法：指令模式扫描整个 code 区，找 "移位4 + 加0x20" 的组合，打印上下文人工确认。
用法: python 47_UV函数定位.py <savestate> [--dump code偏移 条数]
"""
import sys, struct, os
import zstandard as zstd
from capstone import Cs, CS_ARCH_MIPS, CS_MODE_MIPS32

CODE0 = 0xC1A60          # 执行代码在 RAM 的起点（含 exe 0x800 头后的 code 区）
RAM_OFF = 2              # DuckStation blob 内 RAM 起点偏移（已实证）
T_SIZE = 0x112000

md = Cs(CS_ARCH_MIPS, CS_MODE_MIPS32)


def load_ram(sav):
    d = open(sav, 'rb').read()
    pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
    if pos < 0:
        raise SystemExit('未找到 zstd 帧')
    dctx = zstd.ZstdDecompressor()
    obj = dctx.decompressobj()
    obj.decompress(d[pos:pos + 8 * 1024 * 1024])
    obj2 = dctx.decompressobj()
    blob = obj2.decompress(obj.unused_data[:32 * 1024 * 1024])
    return blob[RAM_OFF:RAM_OFF + 0x200000]


def main():
    sav = sys.argv[1]
    ram = load_ram(sav)

    def w(off):
        return struct.unpack_from('<I', ram, CODE0 + off)[0]

    if '--dump' in sys.argv:
        i = sys.argv.index('--dump')
        off = int(sys.argv[i + 1], 0)
        n = int(sys.argv[i + 2])
        for k in range(n):
            o = off + k * 4
            ins = next(md.disasm(ram[CODE0 + o:CODE0 + o + 4], 0x80000000 + CODE0 + o), None)
            if ins is None:
                continue
            extra = ''
            if ins.mnemonic in ('jal', 'j', 'b', 'beq', 'bne', 'beqz', 'bnez', 'bgez', 'blez', 'bgtz', 'bltz'):
                try:
                    t = int(ins.op_str.split(',')[-1].strip(), 16)
                    extra = '   -> code %#x' % (t - 0x80000000 - CODE0)
                except Exception:
                    pass
            print('  code %06x VA %08x: %-8s %-24s%s' % (o, ins.address, ins.mnemonic, ins.op_str, extra))
        return

    # 扫描 addiu rt, rs, 0x20 且前 8 条内有 sll rt2, rs, 4
    cands = []
    for off in range(0, T_SIZE - 0x60, 4):
        i = w(off)
        if (i >> 26) != 0x09 or (i & 0xFFFF) != 0x20:
            continue
        rs_i = (i >> 21) & 31
        rt_i = (i >> 16) & 31
        if rt_i in (29, 31):
            continue
        for k in range(1, 9):
            j = w(off - k * 4)
            if (j >> 26) == 0 and ((j >> 6) & 31) == 4 and ((j >> 16) & 31) == rs_i:
                cands.append(off)
                break
    print('UV 候选数: %d' % len(cands))
    for c in cands[:16]:
        print()
        print('--- code %#x VA %08x ---' % (c, 0x80000000 + CODE0 + c))
        for k in range(-8, 6):
            o = c + k * 4
            if o < 0:
                continue
            ins = next(md.disasm(ram[CODE0 + o:CODE0 + o + 4], 0x80000000 + CODE0 + o), None)
            if ins is None:
                continue
            mark = '>>' if k == 0 else '  '
            print('%s %08x: %-8s %s' % (mark, ins.address, ins.mnemonic, ins.op_str))


if __name__ == '__main__':
    main()
