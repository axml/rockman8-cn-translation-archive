# -*- coding: utf-8 -*-
"""
第 2 件工具：扫描文本
=====================================================================
拿一张编码表，把 ROM 从头到尾扫一遍，把"看起来像正常文本"的片段
全揪出来。相当于给游戏做 CT —— 你会第一次看到游戏里的对白都躺在哪。

关键：随机字节也能"碰巧"解码成字，所以本工具带两道过滤——
  · 质量分：一段里真正的全角假名/汉字必须占够比例
    （半角片假名 0xA1-0xDF 是最主要的噪音源，要压低它的权重）
  · 重复字：连续重复同一个字超过 N 次的基本都是图形数据，不是文本

产出：01_装甲机器人GX/03_文本_原文译文/扫描结果_<ROM名>.csv

用法：
    python 02_扫描文本.py 01_装甲机器人GX/00_原始ROM/xxx.gba
    python 02_扫描文本.py 01_装甲机器人GX/00_原始ROM/xxx.gba --tbl 01_装甲机器人GX/02_编码表/gbk.tbl --quality 0.4
参数：
    --tbl        用哪张编码表，默认 shift_jis.tbl
    --min        片段至少多少字节才算数，默认 6
    --max        片段最长多少字节，默认 400
    --min-jp     片段里至少含多少个全角日文字，默认 2
    --quality    质量分阈值 0~1，默认 0.55，越小抓得越多也越脏
    --kana       假名占比下限 0~1，默认 0.35。这是区分"真日文"和
                 "假汉字噪音"最有效的一条；噪音多就调高，漏了真文本就调低
    --max-repeat 同一个字最多连续重复几次，默认 4，超过就丢弃
    --join       额外当作"连接符"的字节，逗号分隔，例如 0a,00
    --from/--to  只扫描指定区间，如 --from 0x300000 --to 0x320000
                 （已确认文本在某区域时用它，能一次性排掉所有噪音）
=====================================================================
"""

import os
import sys
import csv
import argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tblutils import load_tbl, decode_at, open_out

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTDIR = os.path.join(ROOT, '01_装甲机器人GX/03_文本_原文译文')


def is_halfkana(ch):
    """半角片假名 —— 噪音的主要来源。"""
    return 0xFF61 <= ord(ch) <= 0xFF9F


def is_full_jp(ch):
    """全角假名 / 汉字 / 日文标点 —— 真正的文本成分。"""
    o = ord(ch)
    return ((0x3040 <= o <= 0x30FF)      # 平假名 / 全角片假名
            or (0x4E00 <= o <= 0x9FFF)   # 汉字
            or (0x3000 <= o <= 0x303F)   # 日文标点
            or (0xFF01 <= o <= 0xFF60))  # 全角符号


def quality_score(text):
    """真正的文本成分占比。"""
    if not text:
        return 0.0
    return sum(1 for c in text if is_full_jp(c)) / float(len(text))


def is_kana(ch):
    """平假名 / 片假名（半角片假名不算）。"""
    o = ord(ch)
    return 0x3041 <= o <= 0x309F or 0x30A0 <= o <= 0x30FF


def kana_ratio(text):
    """假名占比 —— 区分"真日文"和"假汉字噪音"的关键指标。

    日文正文的假名占比通常在 60% 以上（日语靠假名承担语法），
    就算是全片假名的道具名也有 90%+。而随机字节解出来的"生僻汉字"
    几乎没有假名。这一条能干掉绝大多数噪音。
    """
    if not text:
        return 0.0
    return sum(1 for c in text if is_kana(c)) / float(len(text))


def max_repeat(text):
    """同一个字最长连续重复几次。"""
    if not text:
        return 0
    best = cur = 1
    for i in range(1, len(text)):
        cur = cur + 1 if text[i] == text[i - 1] else 1
        if cur > best:
            best = cur
    return best


def scan(data, b1, b2, opt, lo=0, hi=None):
    runs = []
    stats = {'total': 0, 'len': 0, 'jp': 0, 'quality': 0, 'kana': 0, 'repeat': 0}
    n = len(data) if hi is None else min(hi, len(data))
    pos = lo
    start = None
    chars = []
    blen = 0

    def close():
        nonlocal start, chars, blen
        if start is None:
            return
        text = ''.join(chars)
        stats['total'] += 1
        if not (opt['min'] <= blen <= opt['max']):
            stats['len'] += 1
        elif sum(1 for c in text if is_full_jp(c)) < opt['min_jp']:
            stats['jp'] += 1
        elif quality_score(text) < opt['quality']:
            stats['quality'] += 1
        elif kana_ratio(text) < opt['kana']:
            stats['kana'] += 1
        elif max_repeat(text) > opt['max_repeat']:
            stats['repeat'] += 1
        else:
            runs.append((start, blen, text))
        start, chars, blen = None, [], 0

    while pos < n:
        if start is None and pos + 3 < n and \
                data[pos] == 0 and data[pos + 1] == 0 and \
                data[pos + 2] == 0 and data[pos + 3] == 0:
            pos += 4
            continue

        ch, size = decode_at(data, pos, b1, b2)
        if size:
            if start is None:
                start = pos
            chars.append(ch)
            blen += size
            pos += size
            continue

        if start is not None and data[pos] in opt['joins']:
            chars.append('\n')
            blen += 1
            pos += 1
            continue

        close()
        pos += 1

    close()
    return runs, stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('rom')
    ap.add_argument('--tbl', default=None)
    ap.add_argument('--min', type=int, default=6)
    ap.add_argument('--max', type=int, default=400)
    ap.add_argument('--min-jp', type=int, default=2)
    ap.add_argument('--quality', type=float, default=0.55)
    ap.add_argument('--kana', type=float, default=0.35,
                    help='假名占比下限，默认 0.35，越小抓得越多也越脏')
    ap.add_argument('--max-repeat', type=int, default=4)
    ap.add_argument('--join', default='')
    ap.add_argument('--from', dest='lo', default=None, help='只扫描这个偏移之后，如 0x300000')
    ap.add_argument('--to', dest='hi', default=None, help='只扫描到这个偏移之前，如 0x320000')
    args = ap.parse_args()

    rom_path = args.rom
    if not os.path.isabs(rom_path):
        rom_path = os.path.join(ROOT, rom_path)
    if not os.path.exists(rom_path):
        print('找不到 ROM 文件：%s' % rom_path)
        return 1

    tbl_path = args.tbl
    if tbl_path is None:
        tbl_path = os.path.join(ROOT, '01_装甲机器人GX/02_编码表', 'shift_jis.tbl')
    elif not os.path.isabs(tbl_path):
        tbl_path = os.path.join(ROOT, tbl_path)
    if not os.path.exists(tbl_path):
        print('找不到编码表：%s' % tbl_path)
        print('请先运行 01_生成编码表.py')
        return 1

    joins = set()
    for part in args.join.split(','):
        part = part.strip()
        if part:
            joins.add(int(part, 16))

    data = open(rom_path, 'rb').read()
    b1, b2 = load_tbl(tbl_path)

    print('=' * 60)
    print('第 2 步 / 扫描文本')
    print('=' * 60)
    print('  ROM    : %s  (%.2f MB)' % (os.path.basename(rom_path), len(data) / 1048576))
    print('  编码表 : %s  (单字节 %d 条 / 双字节 %d 条)'
          % (os.path.basename(tbl_path), len(b1), len(b2)))
    print('  正在扫描……')

    opt = {'min': args.min, 'max': args.max, 'min_jp': args.min_jp,
           'quality': args.quality, 'kana': args.kana,
           'max_repeat': args.max_repeat, 'joins': joins}
    lo = int(args.lo, 0) if args.lo else 0
    hi = int(args.hi, 0) if args.hi else None
    if lo or hi:
        print('  范围   : 0x%06X ~ %s' % (lo, '0x%06X' % hi if hi else '结尾'))
    runs, stats = scan(data, b1, b2, opt, lo, hi)

    os.makedirs(OUTDIR, exist_ok=True)
    base = os.path.splitext(os.path.basename(rom_path))[0]
    out = os.path.join(OUTDIR, '扫描结果_%s.csv' % base)

    total_bytes = sum(r[1] for r in runs)
    f, out = open_out(out)
    with f:
        w = csv.writer(f)
        w.writerow(['编号', '偏移HEX', '偏移DEC', '字节数', '字符数', '原文'])
        for i, (off, blen, text) in enumerate(runs, 1):
            w.writerow([i, '0x%06X' % off, off, blen, len(text), text])

    print()
    print('  ✅ 通过筛选 %d 段，合计 %d 字节' % (len(runs), total_bytes))
    print('  ⬜ 已滤除   %d 段（按原因）：' % (stats['total'] - len(runs)))
    print('        长度不合    %d' % stats['len'])
    print('        日文字不足  %d' % stats['jp'])
    print('        质量分太低  %d   <- 乱码主要死在这里' % stats['quality'])
    print('        假名不够    %d   <- 假汉字噪音死在这里' % stats['kana'])
    print('        重复字过多  %d   <- 图形数据被识破了' % stats['repeat'])
    print()

    if runs:
        print('  最长的 8 段：')
        for off, blen, text in sorted(runs, key=lambda r: -r[1])[:8]:
            preview = text.replace('\n', ' / ')
            if len(preview) > 46:
                preview = preview[:46] + '…'
            print('    0x%06X  %4d字节  %s' % (off, blen, preview))
    else:
        print('  ⚠️  一段都没通过筛选。这不是失败，而是一个明确的诊断：')
        print('     说明这个游戏的文本不是"明文 + Shift-JIS"存储的。')
        print('     三种可能，按常见程度排序：')
        print('       1) 文本被压缩存储 —— 见于大多数大型 RPG')
        print('       2) 游戏用了自定义编码 —— 需要用 CrystalTile2 反查')
        print('       3) 文本量确实很少（如纯动作游戏）')
        print()
        print('     可以试着放宽看看能不能捞到东西：')
        print('       --quality 0.3 --min-jp 0 --max-repeat 12')
        print('     如果这样还是一堆垃圾，那就是真被压缩了。')

    print()
    print('  结果已写入：%s' % os.path.relpath(out, ROOT))
    return 0


if __name__ == '__main__':
    sys.exit(main())
