# -*- coding: utf-8 -*-
"""
第 4 件工具：生成中文点阵字库
=====================================================================
这是整个汉化里技术含量最高的一步，也是最容易劝退的一步。
好消息是：只要你有了译文，剩下的机械活儿这个脚本全包。

它做四件事：
  1. 从译文里自动抽出一个不重复的"生字表"
  2. 用你指定的字体，把每个字渲染成 N×N 的点阵
  3. 打包成游戏能读的二进制字模 + 一张可以肉眼检查的预览图
  4. 生成配套的编码表，让"第几个字"和"编码"对应上

产出（都在 01_装甲机器人GX/04_字库/）：
  字模_16x16.bin         二进制字模，按序号顺序排列，直接喂给替换工具
  字模_16x16.png         1:1 的图集，可以直接拖进 YY-CHR / CrystalTile2
  预览_16x16.png         放大 4 倍并带网格，给你肉眼检查有没有糊字缺字
  字模_16x16_索引.csv    字符 -> 序号 -> 在 .bin 里的字节偏移
  字模_16x16.tbl         字符 -> 编码，供回写文本时使用

用法：
    python 04_生成中文点阵字库.py --chars 01_装甲机器人GX/03_文本_原文译文/对照表.csv
    python 04_生成中文点阵字库.py --chars 生字表.txt --size 12 --font C:/Windows/Fonts/simsun.ttc
参数：
    --chars   字符来源：可以是 CSV（自动读"译文"列）或纯文本文件
    --size    点阵边长，GBA 常见 12 或 16，默认 16
    --font    字体文件，默认黑体（16 点阵下笔画最清晰）
    --base    编码起始值，默认 0x0000（要跟游戏的字库映射规则对齐）
    --cols    图集每行放几个字，默认 32
    --y-offset 整行上/下微调像素，字偏高就填正数
    --threshold 灰度阈值，默认 128，字太淡调低、太糊调高
=====================================================================
"""

import os
import sys
import csv
import math
import argparse

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTDIR = os.path.join(ROOT, '01_装甲机器人GX/04_字库')

DEFAULT_FONT = 'C:/Windows/Fonts/simhei.ttf'


def collect_chars(path):
    """从 CSV 或 txt 里抽出不重复的字符，按码位排序。"""
    chars = set()
    if path.lower().endswith('.csv'):
        rows = None
        for enc in ('utf-8-sig', 'gbk', 'utf-8'):
            try:
                with open(path, 'r', encoding=enc, newline='') as f:
                    rows = list(csv.DictReader(f))
                break
            except UnicodeDecodeError:
                continue
        if rows is None:
            raise RuntimeError('读不出这个 CSV 的编码')
        col = None
        for name in ('译文', '中文', '翻译', 'target', 'zh'):
            if rows and name in rows[0]:
                col = name
                break
        if col is None:
            raise RuntimeError('CSV 里找不到"译文"列，无法抽取生字')
        for r in rows:
            chars.update((r.get(col) or '').strip())
    else:
        with open(path, 'r', encoding='utf-8-sig', errors='replace') as f:
            chars.update(f.read())

    chars.discard('\n')
    chars.discard('\r')
    chars.discard('\t')
    chars.discard(' ')
    chars.discard('\u3000')
    return sorted(chars)


def render_glyph(ch, font, size, threshold, y_offset):
    """把一个字渲染成 size×size 的 1bpp 点阵。渲染失败返回 None。"""
    img = Image.new('L', (size, size), 0)
    d = ImageDraw.Draw(img)
    try:
        asc, _ = font.getmetrics()
    except Exception:
        asc = size
    try:
        d.text((size / 2.0, asc + y_offset), ch, fill=255,
               font=font, anchor='ms')
    except Exception:
        return None
    if img.getbbox() is None:
        return None
    return img.point(lambda p: 255 if p >= threshold else 0, mode='1')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chars', required=True, help='CSV 或 txt 字符来源')
    ap.add_argument('--size', type=int, default=16)
    ap.add_argument('--font', default=DEFAULT_FONT)
    ap.add_argument('--base', default='0x0000')
    ap.add_argument('--cols', type=int, default=32)
    ap.add_argument('--y-offset', type=int, default=0)
    ap.add_argument('--threshold', type=int, default=128)
    args = ap.parse_args()

    src = args.chars
    if not os.path.isabs(src):
        src = os.path.join(ROOT, src)
    if not os.path.exists(src):
        print('找不到字符来源文件：%s' % src)
        return 1
    if not os.path.exists(args.font):
        print('找不到字体文件：%s' % args.font)
        return 1

    base = int(args.base, 0)
    size = args.size
    row_bytes = int(math.ceil(size / 8.0))
    glyph_bytes = row_bytes * size

    print('=' * 60)
    print('第 4 步 / 生成中文点阵字库')
    print('=' * 60)

    chars = collect_chars(src)
    print('  字符来源: %s' % os.path.basename(src))
    print('  字体    : %s' % os.path.basename(args.font))
    print('  点阵    : %d x %d  （每个字 %d 字节）' % (size, size, glyph_bytes))
    print('  生字表  : %d 个不重复字符' % len(chars))
    print()

    if len(chars) > 6000:
        print('  ⚠️  字符数偏多，GBA 原字库多半放不下，需要在 ROM 里扩容。')
        print('     先做下去，扩容方法见 SOP 文档第 4 步。')
        print()

    font = ImageFont.truetype(args.font, size)

    os.makedirs(OUTDIR, exist_ok=True)
    tag = '%dx%d' % (size, size)

    glyphs = []
    missing = []
    for ch in chars:
        g = render_glyph(ch, font, size, args.threshold, args.y_offset)
        if g is None:
            missing.append(ch)
            g = Image.new('1', (size, size), 0)
        glyphs.append((ch, g))

    # --- 1) 二进制字模 ---
    binpath = os.path.join(OUTDIR, '字模_%s.bin' % tag)
    with open(binpath, 'wb') as f:
        for _, g in glyphs:
            px = g.load()
            for y in range(size):
                byte = 0
                for x in range(size):
                    byte = (byte << 1) | (1 if px[x, y] else 0)
                    if (x + 1) % 8 == 0:
                        f.write(bytes([byte]))
                        byte = 0
                if size % 8:
                    byte <<= (8 - (size % 8))
                    f.write(bytes([byte]))

    # --- 2) 1:1 图集 ---
    cols = args.cols
    rows = int(math.ceil(len(glyphs) / float(cols))) or 1
    sheet = Image.new('1', (cols * size, rows * size), 0)
    for i, (_, g) in enumerate(glyphs):
        sheet.paste(g, ((i % cols) * size, (i // cols) * size))
    sheet_path = os.path.join(OUTDIR, '字模_%s.png' % tag)
    sheet.convert('L').point(lambda p: 255 if p else 0).save(sheet_path)

    # --- 3) 放大预览（带网格和序号，给人看） ---
    scale = 4
    pad = 2
    cell = size * scale + pad
    pw, ph = cols * cell + pad, rows * cell + pad
    preview = Image.new('L', (pw, ph), 40)
    dp = ImageDraw.Draw(preview)
    for i, (ch, g) in enumerate(glyphs):
        cx = pad + (i % cols) * cell
        cy = pad + (i // cols) * cell
        big = g.convert('L').resize((size * scale, size * scale), Image.NEAREST)
        preview.paste(big, (cx, cy))
        dp.rectangle([cx - 1, cy - 1, cx + size * scale, cy + size * scale],
                     outline=70)
    preview_path = os.path.join(OUTDIR, '预览_%s.png' % tag)
    preview.save(preview_path)

    # --- 4) 索引 CSV ---
    idx_path = os.path.join(OUTDIR, '字模_%s_索引.csv' % tag)
    with open(idx_path, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['序号', '字符', 'Unicode', '字节偏移', '编码HEX'])
        for i, (ch, _) in enumerate(glyphs):
            w.writerow([i, ch, 'U+%04X' % ord(ch),
                        i * glyph_bytes, '%04X' % (base + i)])

    # --- 5) 编码表 ---
    tbl_path = os.path.join(OUTDIR, '字模_%s.tbl' % tag)
    with open(tbl_path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('; 中文点阵字库配套编码表\n')
        f.write('; 编码 = 0x%04X + 序号，大端两字节\n' % base)
        for i, (ch, _) in enumerate(glyphs):
            code = base + i
            if code > 0xFFFF:
                break
            f.write('%04X=%s\n' % (code, ch))

    print('  ✅ %s                      %d 字节' % (
        os.path.basename(binpath), len(glyphs) * glyph_bytes))
    print('  ✅ %s                      %d 个字的图集' % (
        os.path.basename(sheet_path), len(glyphs)))
    print('  ✅ %s   -->  先打开这张看字有没有糊' % os.path.basename(preview_path))
    print('  ✅ %s' % os.path.basename(idx_path))
    print('  ✅ %s' % os.path.basename(tbl_path))

    if missing:
        print()
        print('  ⚠️  有 %d 个字渲染出来是空的（字体里没这个字形）：' % len(missing))
        print('     %s' % ''.join(missing[:60]))
        print('     换一个更全的字体（比如 msyh.ttc 微软雅黑）可以解决。')

    print()
    print('  接下来：')
    print('    1. 打开 01_装甲机器人GX/04_字库/%s 检查每个字是否清晰' % os.path.basename(preview_path))
    print('       发虚 -> 调大 --threshold；偏高偏低 -> 调 --y-offset')
    print('    2. 用 CrystalTile2 把 .bin 写入 ROM 的字库位置')
    print('       （原字库放不下时需要先扩容，见 SOP 文档第 4 步）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
