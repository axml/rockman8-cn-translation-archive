# -*- coding: utf-8 -*-
"""
第 3 件工具：译文长度检查（最重要的一件！）
=====================================================================
新手汉化翻车，九成栽在同一件事上：中文译文比原文长，写回 ROM 时
溢出到别的数据上，游戏直接死机。

中文一个字占 2 字节，日文假名也是 2 字节，看着一样长 —— 但日文
一句话往往十几个假名只表达三五个汉字能说清的意思，翻译完常常
"字数变少、字节变多"。所以必须逐条算字节。

本工具读一份对照表 CSV，逐条算出译文要占多少字节，对比可用容量，
给出 ✅ / 🟡 / 🔴 三档结论。

输入 CSV 需要包含这些列（列名认下面这些写法，顺序随意）：
    原文 / 日文 / source      —— 原文
    译文 / 中文 / target      —— 你的译文
    容量字节 / 可用字节        —— （可选）这条最多能放几字节
    偏移DEC / 偏移            —— （可选）ROM 里的位置，方便回写
若没给"容量"，就按原文长度在原文编码下占的字节数来算。

用法：
    python 03_译文长度检查.py 01_装甲机器人GX/03_文本_原文译文/对照表.csv
    python 03_译文长度检查.py 对照表.csv --dst-enc gbk
参数：
    --dst-enc  译文按什么编码算字节，默认 gbk（中文字 2 字节）
               想让"每个字固定 2 字节"就填 utf-16-be
    --warn     紧凑预警线，默认 0.9（用掉 90% 容量就标黄）
=====================================================================
"""

import os
import sys
import csv
import argparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tblutils import open_out

CAND = {
    'src': ['原文', '日文', '原文本', 'source', 'jp'],
    'dst': ['译文', '中文', '翻译', 'target', 'zh'],
    'cap': ['容量字节', '可用字节', '容量', 'capacity'],
    'off': ['偏移DEC', '偏移', 'offset', '地址'],
    'idx': ['编号', 'ID', 'id', '序号'],
}


def pick(fields, key):
    for c in CAND[key]:
        if c in fields:
            return c
    return None


def read_rows(path):
    for enc in ('utf-8-sig', 'gbk', 'utf-8'):
        try:
            with open(path, 'r', encoding=enc, newline='') as f:
                r = csv.DictReader(f)
                return list(r), r.fieldnames
        except UnicodeDecodeError:
            continue
    raise RuntimeError('读不出这个 CSV，请另存为 UTF-8 或 ANSI 编码')


def blen(s, enc):
    try:
        return len(s.encode(enc))
    except Exception:
        return len(s) * 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('csvfile')
    ap.add_argument('--dst-enc', default='gbk')
    ap.add_argument('--src-enc', default='shift_jis')
    ap.add_argument('--warn', type=float, default=0.9)
    args = ap.parse_args()

    path = args.csvfile
    if not os.path.isabs(path):
        path = os.path.join(ROOT, path)
    if not os.path.exists(path):
        print('找不到文件：%s' % path)
        return 1

    rows, fields = read_rows(path)
    if not rows:
        print('CSV 是空的。')
        return 1

    c_src, c_dst = pick(fields, 'src'), pick(fields, 'dst')
    c_cap, c_off, c_idx = pick(fields, 'cap'), pick(fields, 'off'), pick(fields, 'idx')

    if not c_dst:
        print('CSV 里找不到"译文"列。当前列名：%s' % fields)
        print('请把翻译结果那一列命名为：译文 / 中文 / target')
        return 1

    print('=' * 60)
    print('第 3 步 / 译文长度检查')
    print('=' * 60)
    print('  文件    : %s' % os.path.basename(path))
    print('  条目数  : %d' % len(rows))
    print('  译文编码: %s' % args.dst_enc)
    print()

    results = []
    ok = warn = over = empty = 0

    for i, row in enumerate(rows, 1):
        src = (row.get(c_src) or '') if c_src else ''
        dst = (row.get(c_dst) or '').strip()
        idx = (row.get(c_idx) or i) if c_idx else i
        off = (row.get(c_off) or '') if c_off else ''

        if c_cap and (row.get(c_cap) or '').strip():
            try:
                cap = int(str(row[c_cap]).strip())
            except ValueError:
                cap = blen(src, args.src_enc)
        else:
            cap = blen(src, args.src_enc)

        used = blen(dst, args.dst_enc)
        left = cap - used

        if not dst:
            status, empty = '⬜ 未翻译', empty + 1
        elif used <= cap * args.warn:
            status, ok = '✅ 放得下', ok + 1
        elif used <= cap:
            status, warn = '🟡 太紧', warn + 1
        else:
            status, over = '🔴 超长', over + 1

        results.append([idx, off, src, dst, used, cap, left, status])

    out = os.path.join(os.path.dirname(path), '长度检查结果.csv')
    f, out = open_out(out)
    with f:
        w = csv.writer(f)
        w.writerow(['编号', '偏移DEC', '原文', '译文',
                    '需字节', '容量', '余量', '状态'])
        w.writerows(results)

    print('  ✅ 放得下 : %d 条' % ok)
    print('  🟡 太紧   : %d 条（用掉九成以上容量，建议再压缩几个字）' % warn)
    print('  🔴 超长   : %d 条（必须改，否则回写时会把游戏写崩）' % over)
    if empty:
        print('  ⬜ 未翻译 : %d 条' % empty)
    print()

    bad = [r for r in results if r[7].startswith('🔴') or r[7].startswith('🟡')]
    if bad:
        bad.sort(key=lambda r: r[6])
        print('  最需要处理的 15 条（余量为负 = 超了多少字节）：')
        print('  %-6s %-8s %-24s %-24s %s' % ('编号', '余量', '原文', '译文', '状态'))
        for r in bad[:15]:
            src = r[2][:22].replace('\n', ' ')
            dst = r[3][:22].replace('\n', ' ')
            print('  %-6s %-8s %-24s %-24s %s' % (r[0], r[6], src, dst, r[7]))
        print()
        print('  怎么改超长的句子：')
        print('    · 去掉"那个 / 的话 / 真是"这类可省的虚词')
        print('    · 长句拆成两条（前提是原文本身就是两句）')
        print('    · 专有名词用简称，并记进术语表保持一致')
    else:
        print('  🎉 没有超长条目，可以直接进入回写阶段。')

    print()
    print('  ✅ 结果已写入：%s' % os.path.relpath(out, ROOT))
    return 0


if __name__ == '__main__':
    sys.exit(main())
