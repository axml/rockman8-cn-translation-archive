# -*- coding: utf-8 -*-
"""
第 9 件工具：字库侦察
=====================================================================
汉化最容易翻车的地方不是翻译，是字库。
中文能不能显示出来，取决于三件事：
  1. 游戏的**字库在哪、什么格式**（1/2/4 bpp、8x8 或 8x16）
  2. 字库有**多少个字形槽位**
  3. 中文生字表能不能塞进这些槽位（不够就得扩容）

这件工具干三件事：

  scan    —— 扫描 ROM，按"字形像不像一个字"给每个区域打分，把字库候选揪出来
  render  —— 把某个偏移按指定格式渲染成 PNG，肉眼确认是不是字库
  table   —— 导出游戏自带的字符表（它是字形排列顺序的钥匙）

用法：
    python 09_侦察字库.py scan   01_装甲机器人GX/00_原始ROM/xxx.gba
    python 09_侦察字库.py table  01_装甲机器人GX/00_原始ROM/xxx.gba --offset 0x3F831E
    python 09_侦察字库.py render 01_装甲机器人GX/00_原始ROM/xxx.gba --offset 0x3F8000 \
           --fmt 4bpp8x8 --tiles 256 --out 01_装甲机器人GX/04_字库/字库候选.png

render 参数：
    --fmt    1bpp8x8 / 2bpp8x8 / 4bpp8x8 / 1bpp8x16 / 2bpp8x16 / 4bpp8x16
    --tiles  渲染多少个字形
    --cols   每行放几个（默认 32）
    --scale  放大倍数（默认 3）
    --msb    像素按高位在前解释（少数游戏如此；默认低位在前=GBA 标准）
    --label  在每格下方标注序号（便于和字符表对照）
=====================================================================
"""

import os
import sys
import argparse

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTDIR = os.path.join(ROOT, '01_装甲机器人GX/04_字库')

FORMATS = {
    '1bpp8x8': (1, 8, 8),
    '2bpp8x8': (2, 8, 8),
    '4bpp8x8': (4, 8, 8),
    '1bpp8x16': (1, 8, 16),
    '2bpp8x16': (2, 8, 16),
    '4bpp8x16': (4, 8, 16),
    '2bpp16x16': (2, 16, 16),
    '4bpp16x16': (4, 16, 16),
    '1bpp16x16': (1, 16, 16),
}

LABEL_FONT = 'C:/Windows/Fonts/msyh.ttc'
if not os.path.exists(LABEL_FONT):
    LABEL_FONT = 'C:/Windows/Fonts/simhei.ttf'


# ---------------------------------------------------------------- 基础

def tile_bytes(bpp, w, h):
    return ((w * bpp + 7) // 8) * h


def decode_tile(d, off, bpp, w, h, msb=False):
    """把一段字节解成 w×h 的像素值矩阵（值是 0..2^bpp-1）。越界返回 None。"""
    rb = (w * bpp + 7) // 8
    if off + rb * h > len(d):
        return None
    maxv = (1 << bpp) - 1
    px = [[0] * w for _ in range(h)]
    for y in range(h):
        base = off + y * rb
        for xb in range(rb):
            b = d[base + xb]
            if bpp == 1:
                if msb:
                    bits = [(b >> (7 - i)) & 1 for i in range(8)]
                else:
                    bits = [(b >> i) & 1 for i in range(8)]
                for i, v in enumerate(bits):
                    x = xb * 8 + i
                    if x < w:
                        px[y][x] = v
            else:
                per = 8 // bpp
                for i in range(per):
                    if msb:
                        v = (b >> ((per - 1 - i) * bpp)) & maxv
                    else:
                        v = (b >> (i * bpp)) & maxv
                    x = xb * per + i
                    if x < w:
                        px[y][x] = v
    return px


def glyph_like(px):
    """判断一个 tile 长得像不像"字"。返回 (像不像, 墨量比, 颜色数)。"""
    h, w = len(px), len(px[0])
    total = h * w
    on = 0
    vals = set()
    for row in px:
        for v in row:
            vals.add(v)
            if v:
                on += 1
    ratio = on / float(total)
    ncol = len(vals)
    # 字形的特征：有墨但不糊满，颜色数很少（字体通常 2~4 色）
    ok = (0.04 <= ratio <= 0.70) and ncol <= 4
    return ok, ratio, ncol


def px_to_img(px, maxv, msb=False):
    h, w = len(px), len(px[0])
    img = Image.new('L', (w, h), 0)
    p = img.load()
    for y in range(h):
        for x in range(w):
            v = px[y][x]
            p[x, y] = 255 if maxv == 0 else int(v * 255.0 / maxv)
    return img


# ---------------------------------------------------------------- scan

def do_scan(data, args):
    win = args.window
    step = max(32, win // 2)
    print('=' * 62)
    print('字库侦察 · scan')
    print('=' * 62)
    print('  ROM   : %s  (%.2f MB)' % (os.path.basename(args.rom), len(data) / 1048576.0))
    print('  窗口  : %d 字节，步进 %d' % (win, step))
    print()

    results = []
    for name, (bpp, w, h) in FORMATS.items():
        tb = tile_bytes(bpp, w, h)
        ntile = win // tb
        if ntile < 4:
            continue
        for order in (False, True):
            best = []
            off = 0
            while off + win <= len(data):
                good = 0
                for i in range(ntile):
                    px = decode_tile(data, off + i * tb, bpp, w, h, order)
                    if px is None:
                        break
                    ok, _, _ = glyph_like(px)
                    if ok:
                        good += 1
                score = good / float(ntile)
                best.append((off, score))
                off += step
            # 合并相邻高分窗口
            runs = []
            cur = None
            for off, score in best:
                if score >= 0.75:
                    if cur is None:
                        cur = [off, off + win, score]
                    else:
                        cur[1] = off + win
                        cur[2] = max(cur[2], score)
                else:
                    if cur is not None:
                        runs.append(cur)
                        cur = None
            if cur is not None:
                runs.append(cur)
            for r in runs:
                results.append((name + ('/msb' if order else ''), r[0], r[1], r[2]))

    if not results:
        print('  ❌ 没有找到明显的字库区域。')
        print('     可能原因：字库被压缩；或字形笔画太粗/太细没通过判据；')
        print('     或游戏用了非常规格式。建议直接用 CrystalTile2 人工找。')
        return 0

    results.sort(key=lambda r: (r[2] - r[1]), reverse=True)
    print('  找到 %d 个候选区（按区域大小排序，前 20）：' % len(results))
    print()
    print('  %-14s %-12s %-12s %-6s %s' % ('格式', '起始', '结束', '大小', '像字比例'))
    print('  ' + '-' * 58)
    for name, lo, hi, score in results[:20]:
        print('  %-14s 0x%06X   0x%06X   %6d  %.0f%%'
              % (name, lo, hi, hi - lo, score * 100))

    print()
    print('  下一步：挑一个候选区跑 render 确认，例如：')
    name, lo, hi, score = results[0]
    print('    python 09_侦察字库.py render %s --offset 0x%06X --fmt %s --tiles 256 --out 01_装甲机器人GX/04_字库/候选.png'
          % (os.path.relpath(args.rom, ROOT), lo, name.split('/')[0]))
    return 0


# ---------------------------------------------------------------- table

def decode_sjis_stream(data, off, limit=8000):
    """从 off 开始按 Shift-JIS 规则解码，返回 (字符列表, 字节跨度)。"""
    chars = []
    i = off
    end = min(len(data), off + limit)
    while i < end:
        b = data[i]
        if b == 0x00:
            break
        if 0x81 <= b <= 0x9F or 0xE0 <= b <= 0xEF:
            if i + 1 >= len(data):
                break
            pair = data[i:i + 2]
            try:
                ch = pair.decode('shift_jis')
            except Exception:
                break
            chars.append(ch)
            i += 2
        elif 0x20 <= b <= 0x7E:
            chars.append(chr(b))
            i += 1
        elif 0xA1 <= b <= 0xDF:
            try:
                chars.append(bytes([b]).decode('shift_jis'))
            except Exception:
                break
            i += 1
        else:
            break
    return chars, i - off


def do_table(data, args):
    off = args.offset
    chars, span = decode_sjis_stream(data, off)
    print('=' * 62)
    print('字库侦察 · table（导出游戏字符表）')
    print('=' * 62)
    print('  起始偏移: 0x%06X' % off)
    print('  字符个数: %d' % len(chars))
    print('  字节跨度: %d  (结束于 0x%06X)' % (span, off + span))
    print()
    print('  --- 全表 ---')
    for i in range(0, len(chars), 64):
        print('  %4d| %s' % (i, ''.join(chars[i:i + 64])))
    print()
    out = args.out
    if not os.path.isabs(out):
        out = os.path.join(ROOT, out)
    with open(out, 'w', encoding='utf-8') as f:
        f.write('\n'.join(chars))
    print('  ✅ 已写入 %s（每行一个字符，可直接当字库顺序表用）'
          % os.path.relpath(out, ROOT))
    return 0


# ---------------------------------------------------------------- render

def do_render(data, args):
    bpp, w, h = parse_fmt(args.fmt)
    tb = tile_bytes(bpp, w, h)
    scale = args.scale
    cols = args.cols
    n = args.tiles
    pad = 3
    label_h = 14 if args.label else 0
    cellw = w * scale + pad
    cellh = h * scale + pad + label_h
    rows = (n + cols - 1) // cols
    img = Image.new('L', (pad + cols * cellw, pad + rows * cellh), 24)
    d = ImageDraw.Draw(img)
    lf = None
    if args.label:
        lf = ImageFont.truetype(LABEL_FONT, 11)

    off = args.offset
    maxv = (1 << bpp) - 1
    for i in range(n):
        px = decode_tile(data, off + i * tb, bpp, w, h, args.msb)
        if px is None:
            break
        g = px_to_img(px, maxv, args.msb).resize((w * scale, h * scale), Image.NEAREST)
        cx = pad + (i % cols) * cellw
        cy = pad + (i // cols) * cellh
        img.paste(g, (cx, cy))
        d.rectangle([cx - 1, cy - 1, cx + w * scale, cy + h * scale], outline=64)
        if lf:
            d.text((cx, cy + h * scale + 1), '%d' % i, fill=170, font=lf)

    out = args.out
    if not os.path.isabs(out):
        out = os.path.join(ROOT, out)
    img.save(out)
    print('  ✅ %s' % os.path.relpath(out, ROOT))
    print('     偏移 0x%06X  格式 %s  %d 个字形' % (args.offset, args.fmt, min(n, (len(data) - args.offset) // tb)))
    print('     打开看看：如果是整齐的字，就是它了；如果全是噪点，换个格式或偏移。')
    return 0


def parse_fmt(s):
    if s not in FORMATS:
        raise SystemExit('未知格式：%s（可选：%s）' % (s, ' / '.join(FORMATS)))
    return FORMATS[s]


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description='字库侦察（GBA/NDS）')
    sub = ap.add_subparsers(dest='cmd')

    p1 = sub.add_parser('scan', help='扫描 ROM 找字库候选区')
    p1.add_argument('rom')
    p1.add_argument('--window', type=int, default=2048)

    p2 = sub.add_parser('table', help='导出游戏字符表')
    p2.add_argument('rom')
    p2.add_argument('--offset', default='0x0')
    p2.add_argument('--out', default='01_装甲机器人GX/02_编码表/游戏字符表.txt')

    p3 = sub.add_parser('render', help='渲染一个区域为 PNG')
    p3.add_argument('rom')
    p3.add_argument('--offset', default='0x0')
    p3.add_argument('--fmt', default='4bpp8x8')
    p3.add_argument('--tiles', type=int, default=256)
    p3.add_argument('--cols', type=int, default=32)
    p3.add_argument('--scale', type=int, default=3)
    p3.add_argument('--msb', action='store_true')
    p3.add_argument('--label', action='store_true')
    p3.add_argument('--out', default='01_装甲机器人GX/04_字库/字库候选.png')

    args = ap.parse_args()
    if not args.cmd:
        print(__doc__)
        return 1

    if getattr(args, 'offset', None) is not None:
        args.offset = int(args.offset, 0)
    path = args.rom
    if not os.path.isabs(path):
        path = os.path.join(ROOT, path)
    if not os.path.exists(path):
        print('找不到 ROM：%s' % path)
        return 1
    args.rom = path
    data = open(path, 'rb').read()

    os.makedirs(OUTDIR, exist_ok=True)
    if args.cmd == 'scan':
        return do_scan(data, args)
    if args.cmd == 'table':
        return do_table(data, args)
    if args.cmd == 'render':
        return do_render(data, args)
    return 1


if __name__ == '__main__':
    sys.exit(main())
