# -*- coding: utf-8 -*-
"""
48_字库上传定位.py —— 阶段2 ③：定位字库 DMA 上传代码

已知：16x16 字体页 = 256x224 texel @ VRAM(0,0x20)，4bpp
      源数据 = COMNCHAR.PAC 内 0x2b000，RAM 副本在 0x8008a6da/0x8009fb62
      上传 GPU packet 特征：
        cpu->vram: 0xA0000000 | (y<<16)|x  → 0xA0200000
        rect.wh  : (h<<16)|w(u16单位)       → 0x00E00080
      或 LoadImage(RECT*) 里 RECT = {x=0,y=0x20,w=0x80,h=0xE0}

扫描：A) 代码里立即数 0xE0 附近有 0x20 和 0x80
      B) 代码/数据里出现 0xA0200000 / 0x00E00080 / 0x00200000
      C) RECT 常量 {0,0x20,0x80,0xE0} 连续半字
用法: python 48_字库上传定位.py <savestate>
"""
import sys, struct
import zstandard as zstd
from capstone import Cs, CS_ARCH_MIPS, CS_MODE_MIPS32

CODE0 = 0xC1A60
RAM_OFF = 2
T_SIZE = 0x112000
md = Cs(CS_ARCH_MIPS, CS_MODE_MIPS32)


def load_ram(sav):
    d = open(sav, 'rb').read()
    pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
    dctx = zstd.ZstdDecompressor()
    o1 = dctx.decompressobj(); o1.decompress(d[pos:pos + 8 * 1024 * 1024])
    o2 = dctx.decompressobj(); blob = o2.decompress(o1.unused_data[:32 * 1024 * 1024])
    return blob[RAM_OFF:RAM_OFF + 0x200000]


def main():
    ram = load_ram(sys.argv[1])

    def w(off):
        return struct.unpack_from('<I', ram, CODE0 + off)[0]

    print('=== B) 常量直搜（全 RAM 含代码+数据）===')
    for val, name in ((0xA0200000, 'packet cpu->vram (0,0x20)'),
                      (0x00E00080, 'rect.wh 128x224'),
                      (0x00200000, 'xy 0/0x20'),
                      (0x00E00040, 'rect.wh 64x224')):
        pat = struct.pack('<I', val)
        hits = []
        s = 0
        while True:
            i = ram.find(pat, s)
            if i < 0:
                break
            hits.append(i)
            s = i + 1
        print('  %08x %-24s 命中 %d: %s' % (val, name, len(hits), [hex(h) for h in hits[:6]]))

    print()
    print('=== C) RECT 常量 {x,y,w,h} 半字序列 ===')
    for rect, name in (((0, 0x20, 0x80, 0xE0), '16px 字库页'),
                       ((0, 0x20, 0x40, 0xE0), '64 宽'),
                       ((0, 0x00, 0x80, 0x20), '8px 字库')):
        pat = struct.pack('<4H', *rect)
        hits = []
        s = 0
        while True:
            i = ram.find(pat, s)
            if i < 0:
                break
            hits.append(i)
            s = i + 1
        print('  %s 命中 %d: %s' % (name, len(hits), [hex(h) for h in hits[:8]]))

    print()
    print('=== A) 代码里 imm=0xE0 且近旁有 0x20/0x80 ===')
    out = []
    for off in range(0, T_SIZE - 4, 4):
        i = w(off)
        opc = i >> 26
        if opc not in (0x09, 0x0D):
            continue
        if (i & 0xFFFF) != 0xE0:
            continue
        if ((i >> 16) & 31) in (29, 31):
            continue
        near = set()
        for k in range(-20, 21):
            o = off + k * 4
            if o < 0 or o >= T_SIZE:
                continue
            j = w(o)
            if (j >> 26) in (0x09, 0x0D):
                near.add(j & 0xFFFF)
        if 0x20 in near and (0x80 in near or 0x40 in near):
            out.append(off)
    print('  候选 %d 个:' % len(out))
    for c in out[:10]:
        print()
        print('  --- code %#x VA %08x ---' % (c, 0x80000000 + CODE0 + c))
        for k in range(-6, 7):
            o = c + k * 4
            ins = next(md.disasm(ram[CODE0 + o:CODE0 + o + 4], 0x80000000 + CODE0 + o), None)
            if ins:
                print('  %s %08x: %-8s %s' % ('>>' if k == 0 else '  ', ins.address, ins.mnemonic, ins.op_str))


if __name__ == '__main__':
    main()
