#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""83_VRAM渲染.py —— 把 savestate 的 VRAM 段渲染成 PNG（16bpp 缩略图 + 4bpp nibble 图）"""
import sys

import zstandard as zstd
from PIL import Image

SAVS = {}


def load_state(p):
    d = open(p, 'rb').read()
    pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
    dc = zstd.ZstdDecompressor()
    o = dc.decompressobj()
    o.decompress(d[pos:pos + 8 * 1024 * 1024])
    o2 = dc.decompressobj()
    return o2.decompress(o.unused_data)


def vram_16bpp(blob, base=0x201DDB):
    v = blob[base:base + 0x100000]
    img = Image.new('RGB', (512, 256))
    px = img.load()
    for y in range(256):
        for x in range(512):
            o = (y * 2) * 2048 + (x * 2) * 2
            w = v[o] | (v[o + 1] << 8)
            r = (w & 0x1F) << 3
            g = ((w >> 5) & 0x1F) << 3
            b = ((w >> 10) & 0x1F) << 3
            px[x, y] = (r, g, b)
    return img


def vram_4bpp(blob, base=0x201DDB):
    """每字节低/高半字节各 4 texel，按 1024 texel/行 排；缩到 1024x512"""
    v = blob[base:base + 0x100000]
    img = Image.new('L', (1024, 512))
    px = img.load()
    for y in range(512):
        row = y * 2048
        for x in range(1024):
            byte = v[row + x // 2]
            nib = (byte >> 4) if (x & 1) else (byte & 0xF)
            px[x, y] = nib * 17
    return img


def main():
    sav = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/_dbg/存档/poc4_1.sav'
    blob = load_state(sav)
    print('blob %d (0x%x)' % (len(blob), len(blob)))
    a = vram_16bpp(blob)
    a.save('03_洛克人8/_dbg/poc4_vram16.png')
    b = vram_4bpp(blob)
    b.save('03_洛克人8/_dbg/poc4_vram4.png')
    print('已存 poc4_vram16.png / poc4_vram4.png')


if __name__ == '__main__':
    main()
