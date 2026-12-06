#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""81_字库真身定位.py —— 从 savestate 找 COMNCHAR 字库在 VRAM 的绝对位置"""
import struct
import sys

import zstandard as zstd

BIN = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
FONT_LBA0 = 23 + 0x2b000 // 2048          # 109
FONT_SECTORS = 0xF000 // 2048             # 30


def read_font():
    f = open(BIN, 'rb')
    parts = []
    for s in range(FONT_LBA0, FONT_LBA0 + FONT_SECTORS):
        f.seek(s * 2352 + 24)
        parts.append(f.read(2048))
    f.close()
    return b''.join(parts)


def load_vram(p):
    d = open(p, 'rb').read()
    pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
    dc = zstd.ZstdDecompressor()
    o = dc.decompressobj()
    o.decompress(d[pos:pos + 16 * 1024 * 1024])
    o2 = dc.decompressobj()
    blob = o2.decompress(o.unused_data[:64 * 1024 * 1024])
    VB = 0x201ddb
    return blob[VB:VB + 0x100000]


def scan_text_codes():
    """检查 v7 文本区是否用到 CA~CF 码"""
    f = open(BIN, 'rb')
    parts = []
    for s in range(23, 40):
        f.seek(s * 2352 + 24)
        parts.append(f.read(2048))
    f.close()
    t = b''.join(parts)          # 文件 0x26000 起 34KB
    cnt = {c: 0 for c in range(0xCA, 0xD0)}
    pos = {}
    for i, b in enumerate(t):
        if 0xCA <= b <= 0xCF:
            cnt[b] += 1
            pos.setdefault(b, []).append(i)
    print('STAGE00 区(文件0x26000起34KB) CA~CF:', {hex(k): v for k, v in cnt.items()})
    for k, ps in pos.items():
        print('  %02x 偏移:' % k, ['0x%x' % (0x26000 + p) for p in ps[:12]])


def main():
    if len(sys.argv) > 2 and sys.argv[2] == 'textscan':
        scan_text_codes()
        return
    sav = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/_dbg/存档/poc4_1.sav'
    font = read_font()
    print('COMNCHAR 读入 %d B' % len(font))

    sig = None
    for off in range(0x200, 0x8000, 8):
        chunk = font[off:off + 16]
        if chunk.count(0) < 12 and len(set(chunk)) > 2:
            sig = (off, bytes(chunk))
            break
    print('签名: 文件+0x%x = %s' % (sig[0], sig[1].hex()))

    vram = load_vram(sav)
    hits = []
    i = vram.find(sig[1])
    while i != -1 and len(hits) < 40:
        u16i = i // 2
        hits.append((u16i % 1024, u16i // 1024))
        i = vram.find(sig[1], i + 1)
    print('VRAM 签名命中 %d 处:' % len(hits))
    for x, y in hits:
        print('  (x=%d, y=%d)' % (x, y))


if __name__ == '__main__':
    main()
