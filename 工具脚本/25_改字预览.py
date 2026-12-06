# -*- coding: utf-8 -*-
"""
25_改字预览.py —— 在原版字块上演示"改成简体中文"的效果（纯预览，不改游戏文件）

做法：读入原版解出的图块 → 抹掉原来的日文字 → 用中文字体在同样位置写简体字。
这就是将来真正汉化时每张图要走的流程，只是真正的汉化会做得更精细（保留原字体风格）。

用法：
    python tools/25_改字预览.py
产出：
    02_双界仪/06_PS1侦察/改字预览.png
"""
import os
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, '02_双界仪/06_PS1侦察', 'BPE渲染_Disc1')
OUT = os.path.join(ROOT, '02_双界仪/06_PS1侦察', '改字预览.png')
FONT_PATH = r'C:\Windows\Fonts\simhei.ttf'

SCALE = 3


def load(name):
    return Image.open(os.path.join(SRC, name)).convert('RGB')


def erase_area(img, box, src_band=(110, 150)):
    """用同列、取自干净纹理带(y=src_band)的颜色逐行覆盖 box 区域（保留石纹质感）"""
    px = img.load()
    x0, y0, x1, y1 = box
    lo, hi = src_band
    for y in range(y0, y1):
        sy = lo + (y - y0) % (hi - lo)
        for x in range(x0, x1):
            px[x, y] = px[x, sy]


def draw_vertical(img, chars, box, font_size, fill):
    """在 box 内竖排画字"""
    x0, y0, x1, y1 = box
    w = x1 - x0
    font = ImageFont.truetype(FONT_PATH, font_size)
    d = ImageDraw.Draw(img)
    n = len(chars)
    step = (y1 - y0) // n
    for i, ch in enumerate(chars):
        bb = d.textbbox((0, 0), ch, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        x = x0 + (w - tw) // 2 - bb[0]
        y = y0 + i * step + (step - th) // 2 - bb[1]
        d.text((x, y), ch, font=font, fill=fill)


def draw_center(img, ch, font_size, fill):
    """在整张图正中画一个字"""
    w, h = img.size
    font = ImageFont.truetype(FONT_PATH, font_size)
    d = ImageDraw.Draw(img)
    bb = d.textbbox((0, 0), ch, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    d.text(((w - tw) // 2 - bb[0], (h - th) // 2 - bb[1]), ch, font=font, fill=fill)


def main():
    # ---- 三组对照：(原版图, 原日文, 新简体, 类型)
    cases = [
        ('DTPAC.PAC_STAT_011.png', '打撃攻撃', '打击攻击', 'bar'),
        ('DTPAC.PAC_MAPT_023.png', '沖', '冲', 'tile'),
        ('DTPAC.PAC_STAT_048.png', '騎', '骑', 'glyph'),
    ]
    pad, gap = 24, 30
    label_h, title_h = 26, 40
    cw = max(load(c[0]).width for c in cases) * SCALE
    ch_ = max(load(c[0]).height for c in cases) * SCALE
    W = pad * 2 + len(cases) * cw + (len(cases) - 1) * gap
    H = title_h + label_h + ch_ + gap + label_h + ch_ + pad * 2

    sheet = Image.new('RGB', (W, H), (24, 24, 28))
    d = ImageDraw.Draw(sheet)
    ft = ImageFont.truetype(FONT_PATH, 20)
    fl = ImageFont.truetype(FONT_PATH, 15)

    d.text((pad, 10), '双界仪 · 原版 vs 简体中文改造预览（示意图）', font=ft, fill=(240, 240, 120))

    y0 = title_h + pad
    d.text((pad, y0 - 22), '原版（游戏内实际资源）', font=fl, fill=(150, 220, 255))
    y1 = y0 + ch_ + gap + label_h
    d.text((pad, y1 - 22), '改成简体中文后（在中文字体下重画，风格待精修）', font=fl, fill=(150, 255, 180))

    for i, (fn, ja, zh, kind) in enumerate(cases):
        x = pad + i * (cw + gap)
        orig = load(fn)

        # 原版
        o = orig.resize((orig.width * SCALE, orig.height * SCALE), Image.NEAREST)
        sheet.paste(o, (x + (cw - o.width) // 2, y0))

        # 简体改造版
        mod = orig.copy()
        if kind == 'bar':
            # 文字在右侧 x28..45, y36..105；量槽在左侧不动
            erase_area(mod, (28, 34, 45, 106))
            draw_vertical(mod, zh, (28, 37, 45, 104), 18, (25, 25, 25))
        elif kind == 'glyph':
            ImageDraw.Draw(mod).rectangle((1, 1, mod.width - 2, mod.height - 2), fill=(0, 0, 0))
            draw_center(mod, zh, int(mod.height * 0.78), (255, 255, 255))
        else:
            ImageDraw.Draw(mod).rectangle((2, 2, mod.width - 3, mod.height - 3), fill=(0, 0, 0))
            draw_center(mod, zh, int(mod.height * 0.72), (255, 255, 255))

        m = mod.resize((mod.width * SCALE, mod.height * SCALE), Image.NEAREST)
        sheet.paste(m, (x + (cw - m.width) // 2, y1))
        d.text((x, y1 + ch_ + 4), '%s  →  %s   (%s)' % (ja, zh, fn.split('_')[-1].replace('.png', '')), font=fl, fill=(220, 220, 220))

    sheet.save(OUT)
    print('已生成 -> %s  (%dx%d)' % (os.path.relpath(OUT, ROOT), W, H))


if __name__ == '__main__':
    main()
