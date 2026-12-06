#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""105_统一字模全量替换.py —— 把成品里所有中文汉字字模换成统一的新字模。

★ 为什么换
  v7 字模 = simhei 超采样 → Zhang-Suen 1px 骨架细化 + 右/下 nib2 亮灰伴随。
  问题：①细化会把复杂汉字塌成别的形状（「量」→ 漏斗）；
        ②蓝框 CLUT 下只有 nib7 可见，伴随像素隐形 → 只剩 1px 细线，
          实机观感就是「缺笔画、看不清」；③逐字手工补丁破坏统一性。

★ 新方案（v8 统一字模）
  Windows simsun.ttc 12px 内嵌点阵（明朝体，横细竖粗、为小字号设计），
  按真实 bbox 裁切 → 等比收进 12x12 框 → 水平居中、底对齐 r15 →
  阈值 0.5 二值化 → **只输出 nib7**。
  · 不细化，笔画天然完整；
  · nib7 在白框(SPRT)与蓝框(POLY_FT4)两种 CLUT 下都可见 → 显示统一；
  · 12x12 框、右侧留 4px 字距，与原版日文假名排版一致；
  · 所有汉字同一套参数，无任何逐字例外。
  原版假名/标点/数字/字母/▲ 等未征用格一律不动。

★ 定位方式（不依赖码表猜偏移）
  逐格比较「v3 成品字库」与「原版字库」，不同的格 = 曾被重绘的汉字格；
  再用分区码表 cell→汉字 反查，逐个重绘。原版格逐字节保持不变。

用法:
  python 105_统一字模全量替换.py 审阅     # 只出全量字模审阅图 + 异常自检
  python 105_统一字模全量替换.py 替换     # 生成 成品_统一字模版/（默认）
"""
import importlib.util as u
import json
import os
import shutil
import sys
from collections import Counter

from PIL import Image, ImageDraw, ImageFont

ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
os.chdir(ROOT)

ORIG = ROOT + '/03_洛克人8/原版/Rockman 8 - Metal Heroes (Japan) (Track 1).bin'
V3_DIR = ROOT + '/03_洛克人8/成品_完全汉化版3'
V3 = V3_DIR + '/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = os.environ.get('MM8_OUT', ROOT + '/03_洛克人8/成品_统一字模版')
REVIEW_DIR = ROOT + '/03_洛克人8/_dbg/字模审阅'

FONT_SUN = 'C:/Windows/Fonts/simsun.ttc'
BOX = 12                 # 字框 12x12（x0..11）
BOTTOM = 15               # 底对齐 r15
GLYPH_SIZE = 12           # 宋体 12px 点阵
THRESH = 0.50
FONT_LEN = 0x7000         # 每份字库 224 行 x 128B
CELLS = 0xE0              # 0x00..0xDF = 224 格

_sp = u.spec_from_file_location('sc', ROOT + '/99_公共/工具/35_文本区全盘扫描.py')
sc = u.module_from_spec(_sp); _sp.loader.exec_module(sc)
_sp2 = u.spec_from_file_location('ps1', ROOT + '/99_公共/工具/31_PS1扇区校验.py')
ps1 = u.module_from_spec(_sp2); _sp2.loader.exec_module(ps1)

# 字库落点：COMNCHAR.PAC @0x2b000 / LABO.PAC @0x39800（文件内偏移，两份原版完全相同）
FONTS = [('STDATA/COMNCHAR.PAC', 0x2b000,
          ROOT + '/03_洛克人8/_dbg/mm8/hack_chartable_A.json'),
         ('STDATA/LABO.PAC', 0x39800,
          ROOT + '/03_洛克人8/_dbg/mm8/menu_chartable_v3.json')]

# 沿用原版字形、不重绘的字符（FIXED + 特殊图形）
KEEP = set('，！？…。▼　 BO S３４５345▲')
# 0x9F 空白格等未征用码位也不重绘


# ---------- 1. 统一字模渲染器 ----------
_FONT = None


def render_char(ch):
    """返回 16 行 bytes（每行 8B，4bpp，低半字节=左像素），只使用 nib7。"""
    global _FONT
    if ch.isspace():
        return [b'\x00' * 8] * 16
    if _FONT is None:
        _FONT = ImageFont.truetype(FONT_SUN, GLYPH_SIZE)
    canvas = Image.new('L', (64, 64), 0)
    ImageDraw.Draw(canvas).text((8, 8), ch, font=_FONT, fill=255)
    bb = canvas.getbbox()
    if bb is None:
        raise ValueError('空字形: %r' % ch)
    gw, gh = bb[2] - bb[0], bb[3] - bb[1]
    k = min(BOX / gw, BOX / gh, 1.0)
    w2, h2 = max(1, round(gw * k)), max(1, round(gh * k))
    glyph = canvas.crop(bb)
    if k != 1.0:
        glyph = glyph.resize((w2, h2), Image.LANCZOS)
    cell = Image.new('L', (16, 16), 0)
    # 统一规则（非逐字例外）：bbox 高度 ≤3px 的扁字（一、二…）若仍贴底，
    # 整条横笔会落到 r15 变成「下划线」；改为垂直居中。
    # 注意：不能按「整个 16 行字格」居中（(16-h2)//2 = r7），那样会比
    # 周围汉字明显偏上 2~3 行（用户 2026-11-09 实机反馈「太靠上」）。
    # 其余汉字 12px 字形底对齐 r15 → 占 r4..r15，视觉中线 r9~r10，
    # 故矮字按这个 12px 字框居中：TOP = BOTTOM - BOX + 1 = r4。
    # h2=1 → r9；h2=3 → r8..r10，中心都落在 r9，与汉字中线一致。
    TOP = BOTTOM - BOX + 1
    y0 = TOP + (BOX - h2) // 2 if h2 <= 3 else BOTTOM - h2 + 1
    cell.paste(glyph, ((BOX - w2) // 2, y0))
    px = cell.load()
    rows = []
    for y in range(16):
        b = bytearray(8)
        for x in range(16):
            if px[x, y] / 255.0 < THRESH:
                continue
            if x % 2 == 0:
                b[x // 2] |= 7
            else:
                b[x // 2] |= 7 << 4
        rows.append(bytes(b))
    return rows


def cell_bytes(font, code):
    band, col = divmod(code, 16)
    base = band * 0x800 + col * 8
    return b''.join(bytes(font[base + r * 128: base + r * 128 + 8])
                    for r in range(16))


def set_cell(font, code, blob):
    assert len(blob) == 128
    band, col = divmod(code, 16)
    base = band * 0x800 + col * 8
    for r in range(16):
        font[base + r * 128: base + r * 128 + 8] = blob[r * 8:r * 8 + 8]


def nibs(blob):
    return [[v for b in blob[r * 8:r * 8 + 8] for v in (b & 15, b >> 4)]
            for r in range(16)]


# ---------- 2. 找出所有被重绘过的格 ----------
def collect():
    sc.BIN = ORIG
    of = {n: (l, z) for n, l, z in sc.list_files()}
    sc.BIN = V3
    vf = {n: (l, z) for n, l, z in sc.list_files()}
    result = []
    for name, base, chart_path in FONTS:
        lo, osz = of[name]
        lv, vsz = vf[name]
        assert lo == lv, '%s LBA 不一致' % name
        sc.BIN = ORIG
        orig = sc.read_at(ORIG, lo, osz)
        sc.BIN = V3
        cur = bytearray(sc.read_at(V3, lv, vsz))
        ofont = orig[base:base + FONT_LEN]
        vfont = cur[base:base + FONT_LEN]
        chart = json.load(open(chart_path, encoding='utf-8'))['ch2cell']
        c2ch = {}
        for ch, c in chart.items():
            c = int(c, 0) if isinstance(c, str) else c
            c2ch.setdefault(c, ch)
        diff = [c for c in range(CELLS)
                if cell_bytes(ofont, c) != cell_bytes(vfont, c)]
        print('[%s] @%#x  与原版不同的格 %d 个' % (name, base, len(diff)), flush=True)
        keep, todo = [], []
        for c in diff:
            ch = c2ch.get(c)
            if ch is None or ch in KEEP:
                keep.append((c, ch))
            else:
                todo.append((c, ch))
        print('  重绘汉字 %d 个；跳过 %d 个（%s）' %
              (len(todo), len(keep),
               ', '.join('%s@%#x' % (ch or '?', c) for c, ch in keep[:8])), flush=True)
        unknown = [c for c, ch in keep if ch is None]
        assert not unknown, '无法反查的格: %s' % [hex(c) for c in unknown]
        result.append(dict(name=name, base=base, lba=lv, size=vsz,
                           buf=cur, orig=orig, diff=diff, todo=todo, keep=keep))
    return result


# ---------- 3. 全量审阅图 + 异常自检 ----------
def review(items):
    os.makedirs(REVIEW_DIR, exist_ok=True)
    all_chars = sorted({ch for it in items for _, ch in it['todo']})
    print('\n== 字模异常自检 ==', flush=True)
    bad = []
    cache = {}
    for ch in all_chars:
        blob = b''.join(render_char(ch))
        cache[ch] = blob
        m = nibs(blob)
        n = sum(1 for row in m for v in row if v)
        # 空白、过密（糊成方块）、触到右边界（超出 12 列）都算异常
        xs = [x for y, row in enumerate(m) for x, v in enumerate(row) if v]
        ys = [y for y, row in enumerate(m) for x, v in enumerate(row) if v]
        if n < 10 or n > 100 or (xs and max(xs) > 11) or (ys and min(ys) < 2):
            bad.append((ch, n, (min(xs), max(xs), min(ys), max(ys)) if xs else None))
    print('  字集 %d 字，异常 %d 个 %s' % (len(all_chars), len(bad), bad[:12]), flush=True)
    print('  nib7 像素/字: min %d / 平均 %.1f / max %d' %
          (min(sum(1 for row in nibs(cache[ch]) for v in row if v) for ch in all_chars),
           sum(sum(1 for row in nibs(cache[ch]) for v in row if v)
               for ch in all_chars) / len(all_chars),
           max(sum(1 for row in nibs(cache[ch]) for v in row if v) for ch in all_chars)),
          flush=True)
    # 分页图鉴：每页 10 列 x 8 行
    SCALE, PAD, CW, CH = 6, 4, 16 * 6 + 4, 16 * 6 + 20
    COLS, ROWS = 10, 8
    lab = ImageFont.truetype(FONT_SUN, 13)
    per = COLS * ROWS
    for page in range((len(all_chars) + per - 1) // per):
        sub = all_chars[page * per:(page + 1) * per]
        out = Image.new('L', (CW * COLS, CH * ROWS), 30)
        dr = ImageDraw.Draw(out)
        for i, ch in enumerate(sub):
            x0, y0 = (i % COLS) * CW, (i // COLS) * CH
            m = nibs(cache[ch])
            for y in range(16):
                for x in range(16):
                    if m[y][x]:
                        dr.rectangle((x0 + 2 + x * SCALE, y0 + 2 + y * SCALE,
                                     x0 + 1 + (x + 1) * SCALE,
                                     y0 + 1 + (y + 1) * SCALE), fill=255)
            dr.text((x0 + 2, y0 + 16 * SCALE + 3), ch, font=lab, fill=210)
        p = '%s/统一字模_第%d页.png' % (REVIEW_DIR, page + 1)
        out.save(p)
        print('  审阅图 %s (%d 字)' % (p, len(sub)), flush=True)
    # 混排对照：用新字模渲染两句实际译文
    samples = ['就算受到敌人攻击也不会被击飞出去哦', '欢迎回来，洛克 接下来要做什么呢？',
               '请帮我制作部件 力量护盾 6个']
    line_h = 16 * 3
    out = Image.new('L', (16 * 3 * 24, line_h * len(samples) + 8), 28)
    dr = ImageDraw.Draw(out)
    for li, s in enumerate(samples):
        for i, ch in enumerate(s):
            blob = cache.get(ch)
            if blob is None:
                blob = b''.join(render_char(ch))
            m = nibs(blob)
            for y in range(16):
                for x in range(16):
                    if m[y][x]:
                        bx, by = i * 16 * 3 + x * 3, li * line_h + 4 + y * 3
                        dr.rectangle((bx, by, bx + 2, by + 2), fill=250)
    p = '%s/统一字模_实际句子.png' % REVIEW_DIR
    out.save(p)
    print('  句子预览 %s' % p, flush=True)
    return cache, bad


# ---------- 4. 写回镜像 ----------
def build(items, cache):
    os.makedirs(OUT_DIR, exist_ok=True)
    out_t1 = OUT_DIR + '/Rockman 8 (CN) (Track 1).bin'
    shutil.copyfile(V3, out_t1)
    SEC, USER = 2352, 24
    # 先在内存里把两份字库全部重绘，再按扇区写回
    patches = {}
    total = 0
    for it in items:
        font = bytearray(it['buf'][it['base']:it['base'] + FONT_LEN])
        for c, ch in it['todo']:
            set_cell(font, c, cache[ch])
            total += 1
        it['newfont'] = bytes(font)
        # 逐块收集需要改写的扇区（相对 PAC 起点）
        for i in range(0, len(font), 2048):
            fo = it['base'] + i
            new, old = bytes(font[i:i + 2048]), bytes(
                it['buf'][fo:fo + 2048])
            if new != old:
                sec = it['lba'] + fo // 2048
                off = fo % 2048
                patches.setdefault(sec, bytearray(
                    bytes(it['buf'][(sec - it['lba']) * 2048:
                                    (sec - it['lba']) * 2048 + 2048])))
                patches[sec][off:off + len(new)] = new
    with open(out_t1, 'r+b') as out:
        for sec, data in sorted(patches.items()):
            out.seek(sec * SEC + USER)
            out.write(bytes(data))
        for sec in sorted(patches):
            out.seek(sec * SEC)
            s = bytearray(out.read(SEC))
            assert s[15] == 2 and not (s[18] & 0x20), '扇区 %d 非 form1' % sec
            ps1.fix_sector(s)
            out.seek(sec * SEC)
            out.write(bytes(s))
    print('\n[image] 重绘 %d 格，改写 %d 扇区，EDC/ECC 已重算' %
          (total, len(patches)), flush=True)

    # 音轨 + cue
    for i, trk in enumerate(['Rockman 8 - Metal Heroes (Japan) (Track 2).bin',
                             'Rockman 8 - Metal Heroes (Japan) (Track 3).bin',
                             'Rockman 8 - Metal Heroes (Japan) (Track 4).bin'], start=2):
        shutil.copyfile(ROOT + '/03_洛克人8/原版/' + trk,
                        OUT_DIR + '/Rockman 8 (CN) (Track %d).bin' % i)
    shutil.copyfile(V3_DIR + '/Rockman 8 (CN).cue', OUT_DIR + '/Rockman 8 (CN).cue')

    # 清单
    with open(OUT_DIR + '/字模替换清单.txt', 'w', encoding='utf-8') as f:
        f.write('完全汉化版 · 统一字模（v8）\n')
        f.write('==================================================\n')
        f.write('渲染：simsun.ttc 12px 点阵 → 12x12 框居中底对齐 → 纯 nib7 二值\n')
        f.write('不细化、无逐字例外；nib7 在白框/蓝框 CLUT 下均可见。\n')
        f.write('原版假名、标点、数字、字母、▲ 及空白格逐字节保持不变。\n\n')
        for it in items:
            f.write('%s @%#x：重绘 %d 格，保留 %d 格\n' %
                    (it['name'], it['base'], len(it['todo']), len(it['keep'])))
            f.write('  %s\n\n' % ' '.join('%s(%#x)' % (ch, c) for c, ch in it['todo']))
    # 自检：回读成品字库逐格 == 渲染结果；未征用格 == v3
    sc.BIN = out_t1
    nf = {n: (l, z) for n, l, z in sc.list_files()}
    ok = 0
    for it in items:
        lba, sz = nf[it['name']]
        got = sc.read_at(out_t1, lba, sz)
        f = got[it['base']:it['base'] + FONT_LEN]
        for c, ch in it['todo']:
            assert cell_bytes(f, c) == cache[ch], '%s %s@%#x 回读不符' % (it['name'], ch, c)
            ok += 1
        for c in range(CELLS):
            if c not in {x[0] for x in it['todo']}:
                assert cell_bytes(f, c) == cell_bytes(it['buf'][it['base']:it['base'] + FONT_LEN], c), \
                    '%s %#x 非目标格被误改' % (it['name'], c)
    a, b = items[0]['newfont'], items[1]['newfont']
    print('[check] %d 格回读全通过；未征用格逐字节保持；两份字库不同=%s' %
          (ok, a != b), flush=True)
    assert a != b
    return total, len(patches)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else '替换'
    items = collect()
    cache, bad = review(items)
    if mode == '审阅':
        print('\n[done] 审阅模式，未改动任何镜像。异常 %d 个' % len(bad))
        return
    assert not bad, '存在异常字模，先修渲染器再替换：%s' % bad
    build(items, cache)


if __name__ == '__main__':
    main()
