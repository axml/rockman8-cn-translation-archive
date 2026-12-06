#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
34_字模图鉴.py —— 渲染洛克人8 字模位图（2bpp 16x16）图鉴

字模位于 COMNCHAR.PAC / LABO.PAC 内的共通块：
  COMNCHAR.PAC 0x02b281 起 0x3d76 字节
  LABO.PAC     0x039a81 起 0x3d76 字节（同一块副本）
每字 32 字节（16x16 2bpp，每行 4 字节）。

用法：python tools/34_字模图鉴.py [原版|汉化|对比] [起始字] [数量]
"""
import os, sys
from PIL import Image

SEC, USER = 2352, 24
ORIG = '03_洛克人8/原版/Rockman 8 - Metal Heroes (Japan) (Track 1).bin'
HACK = '03_洛克人8/解包工作区/mm8.bin'
BASE, LEN, GLYPH = 0x02b281, 0x3d76, 32
OUT = '03_洛克人8/字模图鉴'


def load(path, lba=163764, size=237568):
    f = open(path, 'rb')
    buf = bytearray()
    for i in range((size + 2047) // 2048):
        f.seek((lba + i) * SEC + USER)
        buf += f.read(2048)
    f.close()
    return bytes(buf[:size])


def render_glyph(data, scale=3):
    """32 字节 → 16x16 图（2bpp，值 0 透明黑底，1/2/3 递增灰阶）"""
    W = H = 16
    img = Image.new('L', (W, H), 0)
    px = img.load()
    for y in range(H):
        row = data[y * 4: y * 4 + 4]
        for x in range(W):
            bit = x * 2
            byte = row[bit // 8]
            shift = 6 - (bit % 8)
            val = (byte >> shift) & 3
            px[x, y] = [0, 90, 170, 255][val]
    return img.resize((W * scale, H * scale), Image.NEAREST)


def sheet(bufs_labels, start, count, scale=3, cols=16):
    pad = 4
    cell = 16 * scale + pad
    W = cols * cell
    rows = (count + cols - 1) // cols
    H = rows * cell * len(bufs_labels)
    img = Image.new('L', (W, H), 30)
    for bi, (buf, _) in enumerate(bufs_labels):
        for k in range(count):
            g = start + k
            off = BASE + g * GLYPH
            if off + GLYPH > len(buf):
                break
            im = render_glyph(buf[off:off + GLYPH], scale)
            cx = (k % cols) * cell
            cy = (bi * rows + k // cols) * cell
            img.paste(im, (cx + pad // 2, cy + pad // 2))
    return img


if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else '对比'
    start = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    count = int(sys.argv[3]) if len(sys.argv) > 3 else 128
    os.makedirs(OUT, exist_ok=True)
    o, h = load(ORIG), load(HACK)
    total = LEN // GLYPH
    print(f'字模容量: {LEN} 字节 / 每字 {GLYPH} = {total} 个 16x16 格子')
    if mode in ('原版', '对比'):
        sheet([(o, '原')], start, count).save(f'{OUT}/字模_原版_{start}-{start+count-1}.png')
        print(f'已出图: {OUT}/字模_原版_{start}-{start+count-1}.png')
    if mode in ('汉化', '对比'):
        sheet([(h, '汉')], start, count).save(f'{OUT}/字模_汉化_{start}-{start+count-1}.png')
        print(f'已出图: {OUT}/字模_汉化_{start}-{start+count-1}.png')
    if mode == '对比':
        sheet([(o, '原'), (h, '汉')], start, count).save(f'{OUT}/字模_上下对比_{start}-{start+count-1}.png')
        print(f'已出图: {OUT}/字模_上下对比_{start}-{start+count-1}.png')
