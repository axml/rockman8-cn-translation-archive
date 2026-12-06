# -*- coding: utf-8 -*-
"""
第 1 件工具：生成编码表
=====================================================================
游戏里存的不是"字"，是"字节"。要知道 81 40 这两个字节代表哪个
假名，就需要一张编码表(.tbl)。这一步就是帮你造这张表。

GBA 日文游戏绝大多数用 Shift-JIS；少量中文游戏用 GBK。
如果生成出来的表套到游戏上显示乱码，说明该游戏用的是自定义编码，
需要配合 CrystalTile2 手工修表（见 SOP 文档第 2 步）。

用法：
    python 01_生成编码表.py                    生成日文 + 中文两份
    python 01_生成编码表.py --codec shift_jis   只生成一份
输出目录：01_装甲机器人GX/02_编码表/
=====================================================================
"""

import os
import sys
import argparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTDIR = os.path.join(ROOT, '01_装甲机器人GX/02_编码表')


def build_tbl(codec):
    """把某个编码里所有能解码的字节序列全部枚举出来。"""
    single, double = {}, {}

    for i in range(0x20, 0x100):
        try:
            ch = bytes([i]).decode(codec)
        except Exception:
            continue
        if len(ch) == 1:
            single[i] = ch

    for hi in range(0x80, 0x100):
        for lo in range(0x00, 0x100):
            try:
                ch = bytes([hi, lo]).decode(codec)
            except Exception:
                continue
            if len(ch) == 1:
                double[(hi, lo)] = ch

    return single, double


def write_tbl(path, single, double, title):
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('; %s\n' % title)
        f.write('; 由 01_生成编码表.py 自动生成，可手工增删\n')
        f.write('; 单字节部分\n')
        for i in sorted(single):
            f.write('%02X=%s\n' % (i, escape(single[i])))
        f.write('; 双字节部分\n')
        for k in sorted(double):
            f.write('%02X%02X=%s\n' % (k[0], k[1], escape(double[k])))


def escape(s):
    return s.replace('\\', '\\\\').replace('\n', '\\n').replace('\t', '\\t')


TASKS = [
    ('shift_jis', 'shift_jis.tbl', 'Shift-JIS 编码表（GBA 日文游戏通用）'),
    ('gbk', 'gbk.tbl', 'GBK 编码表（中文 Windows 常用）'),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--codec', default=None,
                    help='只生成指定编码：shift_jis 或 gbk')
    args = ap.parse_args()

    os.makedirs(OUTDIR, exist_ok=True)

    jobs = TASKS if args.codec is None else [t for t in TASKS if t[0] == args.codec]
    if not jobs:
        print('不认识的编码：%s' % args.codec)
        return 1

    print('=' * 60)
    print('第 1 步 / 生成编码表')
    print('=' * 60)
    for codec, fname, title in jobs:
        s, d = build_tbl(codec)
        path = os.path.join(OUTDIR, fname)
        write_tbl(path, s, d, title)
        print('  ✅ %-16s 单字节 %4d 条，双字节 %5d 条  ->  %s'
              % (codec, len(s), len(d), fname))
    print()
    print('  提示：日文游戏先用 shift_jis.tbl 试；')
    print('        如果扫描出来的文本全是乱码，再换 gbk.tbl。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
