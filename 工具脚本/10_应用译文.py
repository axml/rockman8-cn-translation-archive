# -*- coding: utf-8 -*-
"""
10_应用译文.py —— 把分散的译文批次合并成一份完整对照表

为什么这么设计：
    翻译时如果每次都重抄一遍日文原文，很容易抄错，而且浪费篇幅。
    所以批次文件只写「编号,译文」两列，由本工具按编号把译文贴回原文旁边。

用法：
    python tools/10_应用译文.py
        （默认读取 01_装甲机器人GX/03_文本_原文译文/译文批次/ 下所有 译文_*.csv）

    python tools/10_应用译文.py --dir 01_装甲机器人GX/03_文本_原文译文/译文批次

输出：
    01_装甲机器人GX/03_文本_原文译文/译文_全量.csv
    列：编号,出现次数,容量字节,原文,译文

约定：
    译文留空 = 该条不翻译（原文保留不动），通常是图形噪音或代码字符串。
    工具会把这些编号列出来，方便你确认「确实是故意跳过的」。
"""

import os
import re
import csv
import glob
import argparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read_csv(path):
    for enc in ('utf-8-sig', 'gbk', 'utf-8'):
        try:
            with open(path, 'r', encoding=enc, newline='') as f:
                return list(csv.DictReader(f))
        except UnicodeDecodeError:
            continue
    raise RuntimeError('读不出这个 CSV：%s' % path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dir', default='01_装甲机器人GX/03_文本_原文译文/译文批次',
                    help='放批次文件的目录')
    ap.add_argument('--base', default=None,
                    help='原文对照表（默认自动找 对照表_去重_*.csv）')
    ap.add_argument('--out', default=None, help='输出文件名')
    args = ap.parse_args()

    # ---- 找原文对照表 ----
    base = args.base
    if not base:
        cands = glob.glob(os.path.join(ROOT, '01_装甲机器人GX/03_文本_原文译文', '对照表_去重_*.csv'))
        if not cands:
            print('  [×] 找不到 对照表_去重_*.csv，请先跑 [8] 生成对照表')
            return
        base = cands[0]
    elif not os.path.isabs(base):
        base = os.path.join(ROOT, base)

    src = read_csv(base)
    by_id = {}
    for r in src:
        by_id[int(r['编号'])] = r

    # ---- 扫批次 ----
    bdir = args.dir if os.path.isabs(args.dir) else os.path.join(ROOT, args.dir)
    files = sorted(glob.glob(os.path.join(bdir, '*.csv')))
    if not files:
        print('  [×] %s 里没有找到批次文件' % os.path.relpath(bdir, ROOT))
        return

    trans = {}
    dup = []
    for fn in files:
        for r in read_csv(fn):
            try:
                n = int(str(r['编号']).strip())
            except (KeyError, ValueError):
                continue
            t = (r.get('译文') or '').strip()
            if not t:
                continue
            if n in trans and trans[n][0] != t:
                dup.append((n, trans[n][0], t, os.path.basename(fn)))
            trans[n] = (t, os.path.basename(fn))

    # ---- 贴回 ----
    done = 0
    empty = []
    unknown = []
    for n in sorted(by_id):
        if n in trans:
            by_id[n]['译文'] = trans[n][0]
            done += 1
        else:
            by_id[n]['译文'] = ''
            empty.append(n)
    for n in trans:
        if n not in by_id:
            unknown.append(n)

    # ---- 写作 ----
    out = args.out
    if not out:
        out = os.path.join(ROOT, '01_装甲机器人GX/03_文本_原文译文', '译文_全量.csv')
    elif not os.path.isabs(out):
        out = os.path.join(ROOT, out)

    cols = ['编号', '出现次数', '容量字节', '字数', '原文', '译文']
    with open(out, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for n in sorted(by_id):
            w.writerow({c: by_id[n].get(c, '') for c in cols})

    # ---- 报告 ----
    total = len(by_id)
    print()
    print('  ✅ 已翻译     : %d 条' % done)
    print('  ⬜ 未翻译(跳过): %d 条' % len(empty))
    print('  ✅ 覆盖进度   : %.1f%%' % (done * 100.0 / max(1, total)))
    print('  ✅ 输出       : %s' % os.path.relpath(out, ROOT))
    if empty:
        print()
        print('  跳过的编号：')
        line = []
        for n in empty:
            line.append(str(n))
            if len(line) == 20:
                print('    ' + ','.join(line))
                line = []
        if line:
            print('    ' + ','.join(line))
    if dup:
        print()
        print('  ⚠️  同一编号在多个批次里译文不一致，后读的覆盖先读的：')
        for n, a, b, fn in dup[:20]:
            print('    #%d  %s  vs  %s   (%s)' % (n, a, b, fn))
    if unknown:
        print()
        print('  ⚠️  批次里有对照表里不存在的编号：%s'
              % ','.join(str(n) for n in unknown[:20]))


if __name__ == '__main__':
    main()
