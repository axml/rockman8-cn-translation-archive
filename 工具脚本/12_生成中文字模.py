# -*- coding: utf-8 -*-
"""
12_生成中文字模.py —— 把分配表里的"新增"字画成游戏格式的字模

游戏字库格式（本作已探明）：
    主字库 0x3E7D7E 起，2bpp、8x16、每字形 32 字节
    一行 16 行，每行 2 字节；每字节装 4 个像素，低位在前
    像素值 0=背景 3=实笔，1/2 是过渡灰阶

做法：
    用 Windows 自带的黑体把每个字渲染成 8x16 灰度图，再压成 2bpp。
    原版字模本身也是这种"高密度抗锯齿"风格，所以观感能对上。

用法：
    python tools/12_生成中文字模.py            # 生成字模 + 效果预览图
    python tools/12_生成中文字模.py --font C:/Windows/Fonts/msyh.ttc

输出：
    01_装甲机器人GX/04_字库/主字库_汉化.bin     整块主字库（54976 字节），替换后可直接用
    01_装甲机器人GX/04_字库/效果预览.png        挑几句译文按游戏字库拼出来的样子
"""

import os
import csv
import struct
import argparse

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEFAULTS = {
    'tbl_addr': 0x3F543E,
    'tbl_end': 0x3F61AA,
    'font_addr': 0x3E7D7E,
}
GLYPH = 32          # 每字形字节数
GW, GH = 8, 16      # 字形宽高（像素）


def find_rom(hint='Custom Robo GX'):
    d = os.path.join(ROOT, '01_装甲机器人GX/00_原始ROM')
    for f in os.listdir(d):
        if hint.lower() in f.lower() and f.lower().endswith('.gba'):
            return os.path.join(d, f)
    return None


def render_glyph(ch, font_path, ss=6, gamma=0.85, bold_pad=0):
    """把一个字画成 GH 行 x GW 列的 0..3 像素值矩阵"""
    F = ImageFont.truetype(font_path, GH * ss)
    S = GH * ss * 2
    img = Image.new('L', (S, S), 0)
    ImageDraw.Draw(img).text((S // 2, S // 2), ch, fill=255, font=F, anchor='mm')
    bb = img.getbbox()
    if not bb:
        return [0] * (GW * GH)
    img = img.crop(bb).resize((GW, GH), Image.LANCZOS)
    px = img.load()
    vals = []
    for y in range(GH):
        for x in range(GW):
            v = (px[x, y] / 255.0) ** gamma
            vals.append(int(round(v * 3)))
    return vals


def pack_glyph(vals):
    """像素值矩阵 -> 32 字节（2bpp，字节内低位在前）"""
    out = bytearray()
    for y in range(GH):
        b0 = b1 = 0
        for x in range(4):
            b0 |= (vals[y * GW + x] & 3) << (x * 2)
        for x in range(4, GW):
            b1 |= (vals[y * GW + x] & 3) << ((x - 4) * 2)
        out.append(b0)
        out.append(b1)
    return bytes(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rom', default=None)
    ap.add_argument('--alloc', default='01_装甲机器人GX/02_编码表/汉字分配表.csv')
    ap.add_argument('--font', default='C:/Windows/Fonts/simhei.ttf')
    ap.add_argument('--gamma', type=float, default=0.5)
    ap.add_argument('--out', default='01_装甲机器人GX/04_字库/主字库_汉化.bin')
    ap.add_argument('--preview', default='01_装甲机器人GX/04_字库/效果预览.png')
    ap.add_argument('--no-preview', action='store_true')
    args = ap.parse_args()

    rom = args.rom or find_rom()
    if not rom or not os.path.exists(rom):
        print('  [×] 找不到 ROM')
        return 1
    data = open(rom, 'rb').read()

    # ---- 读分配表 ----
    alloc = {}
    for r in csv.DictReader(open(os.path.join(ROOT, args.alloc), encoding='utf-8-sig')):
        alloc[r['字符']] = (int(r['槽号']), r['类型'])
    fresh = {ch: s for ch, (s, t) in alloc.items() if t == '新增'}
    print('  分配表：共 %d 字，其中需新画 %d 字' % (len(alloc), len(fresh)))

    # ---- 生成新字模 ----
    n_slots = (DEFAULTS['tbl_end'] - DEFAULTS['tbl_addr']) // 2
    font = bytearray(data[DEFAULTS['font_addr']:DEFAULTS['font_addr'] + n_slots * GLYPH])
    if len(font) != n_slots * GLYPH:
        print('  [×] 字库区域读取失败')
        return 1

    ok = 0
    for ch, slot in fresh.items():
        vals = render_glyph(ch, args.font, gamma=args.gamma)
        font[slot * GLYPH:(slot + 1) * GLYPH] = pack_glyph(vals)
        ok += 1
    print('  ✅ 新画字模 %d 个' % ok)

    out = os.path.join(ROOT, args.out)
    open(out, 'wb').write(bytes(font))
    print('  ✅ 主字库已生成 : %s（%d 字节）' % (os.path.relpath(out, ROOT), len(font)))

    # ---- 预览：挑几句译文，用"原字模+新字模"拼出游戏里的样子 ----
    if not args.no_preview:
        src = os.path.join(ROOT, '01_装甲机器人GX/03_文本_原文译文/译文_全量.csv')
        rows = list(csv.DictReader(open(src, encoding='utf-8-sig')))
        translated = [r for r in rows if (r.get('译文') or '').strip()]
        # 挑有代表性的：最长的几句 + 几个零件名
        translated.sort(key=lambda r: -len(r['译文']))
        samples = [r['译文'] for r in translated[:4]]
        names = [r['译文'] for r in translated if len(r['译文']) <= 8][:10]
        lines = samples + [''.join(names[:6]), ''.join(names[6:10])]

        scale = 3
        W = max(len(l) for l in lines) * GW * scale + 40
        H = len(lines) * (GH * scale + 10) + 20
        img = Image.new('RGB', (W, H), (24, 24, 28))
        dr = ImageDraw.Draw(img)

        def glyph_img(slot):
            t = font[slot * GLYPH:(slot + 1) * GLYPH]
            g = Image.new('L', (GW, GH), 0)
            p = g.load()
            for y in range(GH):
                for xb in range(2):
                    b = t[y * 2 + xb]
                    for i in range(4):
                        p[xb * 4 + i, y] = ((b >> (i * 2)) & 3) * 85
            return g.resize((GW * scale, GH * scale), Image.NEAREST)

        for li, line in enumerate(lines):
            x = 20
            y = 10 + li * (GH * scale + 10)
            for ch in line:
                if ord(ch) <= 0x7E:
                    x += GW * scale // 2
                    continue
                ent = alloc.get(ch)
                if ent is None:
                    x += GW * scale
                    continue
                img.paste(glyph_img(ent[0]), (x, y), glyph_img(ent[0]))
                x += GW * scale
        pv = os.path.join(ROOT, args.preview)
        img.save(pv)
        print('  ✅ 效果预览     : %s' % os.path.relpath(pv, ROOT))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
