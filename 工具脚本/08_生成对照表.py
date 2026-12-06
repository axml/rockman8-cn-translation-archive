# -*- coding: utf-8 -*-
"""
第 8 件工具：生成对照表（把扫描结果变成"能翻译的工作单"）
=====================================================================
扫描结果是给机器看的，这份工具把它变成给人看、能直接翻译的对照表。

它做三件扫描结果做不到的事：
  1. 去重 —— 游戏里"はい"可能出现 200 次，你只需要翻译 1 次
  2. 算准容量 —— 去 ROM 里数这条文本后面有几个空位，得出真正可用字节数
  3. 过滤 —— 剔掉太短的碎片

两种模式：

  【模式 1】生成翻译工作单（默认）
    python 08_生成对照表.py 01_装甲机器人GX/03_文本_原文译文/扫描结果_xxx.csv --from 0x300000 --to 0x330000
    产出：对照表_去重_<名字>.csv
          列：编号 | 出现次数 | 容量字节 | 字数 | 原文 | 译文
    你要做的：只填"译文"这一列

  【模式 2】把译好的表展开回每个位置
    python 08_生成对照表.py --expand 01_装甲机器人GX/03_文本_原文译文/扫描结果_xxx.csv 01_装甲机器人GX/03_文本_原文译文/对照表_去重_xxx.csv
    产出：写入清单_<名字>.csv  →  直接交给 06_写入文本.py

=====================================================================
控制符说明（原文里会看到，翻译时原样保留、位置不变即可）
    $R  切换成红字（强调用）
    $B  切换回黑字
    $G  切换成绿字
    $N  换行
    $n  换行（行距较小）
    #I  下面这个词是【枪】类零件   ┐
    #A  下面这个词是【手】类零件   │ 这些是图标分类标签，
    #G  下面这个词是【炸弹】类零件 │ 每种后面跟一个道具名，
    #P/#U/#D/#R/#S/#2/#3 …         ┘ 标签本身不翻译，只翻后面的名字

写在译文里的注意事项：
    · 每个 $X / #X 都算 2 字节，都要原样保留
    · 译文总字节数不能超过"容量字节"列（用 03 号工具复核）
=====================================================================
"""

import os
import sys
import csv
import argparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TXT = os.path.join(ROOT, '01_装甲机器人GX/03_文本_原文译文')
ROMDIR = os.path.join(ROOT, '01_装甲机器人GX/00_原始ROM')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tblutils import open_out

MAX_EXTRA = 8      # 结论后面的连续空位最多算这么多，防止越过数组边界


def find_rom(scanname):
    """按扫描结果的文件名去 01_装甲机器人GX/00_原始ROM 里找对应 ROM。"""
    base = scanname
    for pre in ('扫描结果_', '写入清单_', '对照表_去重_'):
        if base.startswith(pre):
            base = base[len(pre):]
    base = os.path.splitext(base)[0]
    for f in os.listdir(ROMDIR):
        if os.path.splitext(f)[0] == base:
            return os.path.join(ROMDIR, f)
    return None


def capacity(rom, off, blen):
    """算出这条文本真正能用多少字节。

    字符串以 0x00 结尾，后面还跟着若干对齐用的 0x00。
    这些空位都可以拿来放译文，只要最后留一个 0x00 当结尾就行。
    """
    p = off + blen
    z = 0
    while p + z < len(rom) and rom[p + z] == 0 and z < MAX_EXTRA:
        z += 1
    return blen + max(0, z - 1)


def read_scan(path):
    for enc in ('utf-8-sig', 'gbk', 'utf-8'):
        try:
            with open(path, 'r', encoding=enc, newline='') as f:
                return list(csv.DictReader(f))
        except UnicodeDecodeError:
            continue
    raise RuntimeError('读不出这个 CSV')


def looks_like_chartable(s):
    """判断一条是不是"字库字符表"而不是要翻译的文本。

    字库表长这样：@・？ー−∞＾１２３４５…ＡＢＣＤ…
    特征是每个字符都不重复 —— 真人写的句子不可能做到。
    """
    if len(s) < 40:
        return False
    return len(set(s)) / float(len(s)) > 0.8


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('scan', help='扫描结果 CSV')
    ap.add_argument('dedup', nargs='?', help='（--expand 模式）填好译文的去重对照表')
    ap.add_argument('--expand', action='store_true')
    ap.add_argument('--from', dest='lo', default=None)
    ap.add_argument('--to', dest='hi', default=None)
    ap.add_argument('--min', type=int, default=4, help='短于这么多字节的忽略，默认 4')
    ap.add_argument('--rom', default=None)
    args = ap.parse_args()

    scanpath = args.scan if os.path.isabs(args.scan) else os.path.join(ROOT, args.scan)
    if not os.path.exists(scanpath):
        print('找不到文件：%s' % scanpath)
        return 1

    rompath = args.rom
    if rompath:
        rompath = rompath if os.path.isabs(rompath) else os.path.join(ROOT, rompath)
    else:
        rompath = find_rom(os.path.basename(scanpath))
    if not rompath or not os.path.exists(rompath):
        print('找不到对应的 ROM，请用 --rom 指定。')
        return 1

    rom = open(rompath, 'rb').read()
    rows = read_scan(scanpath)
    name = os.path.splitext(os.path.basename(rompath))[0]

    # ================= 模式 2：展开 =================
    if args.expand:
        if not args.dedup:
            print('--expand 模式还需要指定填好译文的对照表。')
            return 1
        dpath = args.dedup if os.path.isabs(args.dedup) else os.path.join(ROOT, args.dedup)
        if not os.path.exists(dpath):
            print('找不到文件：%s' % dpath)
            return 1

        trans = {}
        empty = 0
        for r in read_scan(dpath):
            k = (r.get('原文') or '').strip()
            v = (r.get('译文') or '').strip()
            if k:
                trans[k] = v
                if not v:
                    empty += 1

        out_rows = []
        missing = set()
        for i, r in enumerate(rows, 1):
            src = r['原文']
            if src not in trans:
                missing.add(src)
                continue
            if not trans[src]:
                continue
            off = int(r['偏移DEC'])
            cap = capacity(rom, off, int(r['字节数']))
            out_rows.append([i, off, cap, src, trans[src]])

        out = os.path.join(TXT, '写入清单_%s.csv' % name)
        f, out = open_out(out)
        with f:
            w = csv.writer(f)
            w.writerow(['编号', '偏移DEC', '容量字节', '原文', '译文'])
            w.writerows(out_rows)

        print('=' * 60)
        print('第 8 步 / 展开译文到每个位置')
        print('=' * 60)
        print('  已填入译文的条目: %d 条' % len(out_rows))
        print('  对照表里还空着的: %d 条' % empty)
        if missing:
            print('  对照表里没收录的原文: %d 种（这些会被跳过）' % len(missing))
        print()
        print('  ✅ 写入清单：%s' % os.path.relpath(out, ROOT))
        print()
        print('  下一步：')
        print('    python 03_译文长度检查.py %s' % os.path.relpath(out, ROOT))
        print('    python 06_写入文本.py 01_装甲机器人GX/00_原始ROM/%s.gba %s 01_装甲机器人GX/01_解包工作区/%s_汉化版.gba'
              % (name, os.path.relpath(out, ROOT), name))
        return 0

    # ================= 模式 1：生成工作单 =================
    lo = int(args.lo, 0) if args.lo else 0
    hi = int(args.hi, 0) if args.hi else None

    groups = {}
    skipped_short = 0
    chartables = []
    for r in rows:
        off = int(r['偏移DEC'])
        if off < lo or (hi is not None and off >= hi):
            continue
        blen = int(r['字节数'])
        if blen < args.min:
            skipped_short += 1
            continue
        src = r['原文']
        cap = capacity(rom, off, blen)
        if looks_like_chartable(src):
            chartables.append('%s  (0x%06X)' % (src[:40], off))
            continue
        if src not in groups:
            groups[src] = {'n': 0, 'cap': cap}
        groups[src]['n'] += 1
        groups[src]['cap'] = min(groups[src]['cap'], cap)

    print('=' * 60)
    print('第 8 步 / 生成翻译工作单')
    print('=' * 60)
    print('  ROM      : %s' % os.path.basename(rompath))
    print('  扫描结果 : %s（%d 段）' % (os.path.basename(scanpath), len(rows)))
    if lo or hi:
        print('  取值区间 : 0x%06X ~ %s' % (lo, '0x%06X' % hi if hi else '结尾'))
    print('  扫描段短于 %d 字节被跳过: %d' % (args.min, skipped_short))
    print()

    items = sorted(groups.items(), key=lambda kv: -kv[1]['n'])
    total_chars = sum(len(k) for k, _ in items)

    out = os.path.join(TXT, '对照表_去重_%s.csv' % name)
    f, out = open_out(out)
    with f:
        w = csv.writer(f)
        w.writerow(['编号', '出现次数', '容量字节', '字数', '原文', '译文'])
        for i, (src, info) in enumerate(items, 1):
            w.writerow([i, info['n'], info['cap'], len(src), src, ''])

    print('  ✅ 去重后待翻译 : %d 条（原始 %d 段）' % (len(items), len(rows)))
    print('  ✅ 合计字符数   : %d' % total_chars)
    if chartables:
        print('  ⏭️  已剔除字库表 : %d 条（这些是游戏的字符表，不是文本）'
              % len(chartables))
    print('  ✅ 工作单       : %s' % os.path.relpath(out, ROOT))
    print()
    print('  出现最多的 12 条（重复率高，优先翻这些收益最大）：')
    for src, info in items[:12]:
        s = src.replace('\n', '/')
        print('    %4d 次  %3d字节  %s' % (info['n'], len(src), s[:44]))
    print()
    print('  下一步：在 Excel 里打开工作单，只填"译文"列。')
    print('         填完把文件名发我，我帮你核对长度和术语一致性。')
    print('         也可以用 03 号工具先自查长度：')
    print('           python 03_译文长度检查.py %s' % os.path.relpath(out, ROOT))
    return 0


if __name__ == '__main__':
    sys.exit(main())
