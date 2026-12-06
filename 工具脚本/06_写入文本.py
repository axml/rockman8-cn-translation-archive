# -*- coding: utf-8 -*-
"""
第 6 件工具：把译文写回 ROM
=====================================================================
前五步做完，这一步把中文真正塞进 ROM 里。

重要前提：本工具只处理"定长文本"——也就是每条文本在 ROM 里的位置
和最大长度是固定的（最常见的情况）。它会在原位置写入译文，剩下的
空间用 0x00 补齐，保证不越界。

如果游戏用的是"指针表 + 变长文本"（文本首地址由一张指针表指定），
或者文本被压缩过，那么这个工具不够用，需要用 Atlas 配合指针表来
回写 —— 见 SOP 文档第 6 步。

用法：
    python 06_写入文本.py <原版ROM> <对照表.csv> <输出ROM>
参数：
    --dst-enc  译文编码，默认 gbk
    --pad      不足部分用什么字节补齐，默认 00
    --force    即使有超长条目也强行写入（截断），默认跳过超长条目
=====================================================================
"""

import os
import sys
import csv
import argparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CAND = {
    'src': ['原文', '日文', '原文本'],
    'dst': ['译文', '中文', '翻译'],
    'cap': ['容量字节', '可用字节', '容量'],
    'off': ['偏移DEC', '偏移', 'offset', '地址'],
    'idx': ['编号', 'ID', '序号'],
}


def pick(fields, key):
    for c in CAND[key]:
        if c in fields:
            return c
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('rom')
    ap.add_argument('csvfile')
    ap.add_argument('outrom')
    ap.add_argument('--dst-enc', default='gbk')
    ap.add_argument('--src-enc', default='shift_jis')
    ap.add_argument('--pad', default='00')
    ap.add_argument('--force', action='store_true')
    args = ap.parse_args()

    def rp(p):
        return p if os.path.isabs(p) else os.path.join(ROOT, p)

    rom_path, csv_path, out_path = rp(args.rom), rp(args.csvfile), rp(args.outrom)
    for p in (rom_path, csv_path):
        if not os.path.exists(p):
            print('找不到文件：%s' % p)
            return 1

    rows = None
    fields = None
    for enc in ('utf-8-sig', 'gbk', 'utf-8'):
        try:
            with open(csv_path, 'r', encoding=enc, newline='') as f:
                r = csv.DictReader(f)
                rows = list(r)
                fields = r.fieldnames
            break
        except UnicodeDecodeError:
            continue
    if rows is None:
        print('读不出对照表 CSV')
        return 1

    c_off, c_dst = pick(fields, 'off'), pick(fields, 'dst')
    c_cap, c_idx = pick(fields, 'cap'), pick(fields, 'idx')
    c_src = pick(fields, 'src')

    if not c_off or not c_dst:
        print('对照表必须有"偏移DEC"和"译文"两列。当前列名：%s' % fields)
        return 1

    data = bytearray(open(rom_path, 'rb').read())
    original = bytes(data)
    pad = int(args.pad, 16)

    print('=' * 60)
    print('第 6 步 / 写入文本')
    print('=' * 60)
    print('  ROM     : %s' % os.path.basename(rom_path))
    print('  对照表  : %s' % os.path.basename(csv_path))
    print('  译文编码: %s' % args.dst_enc)
    print()

    written = skipped = empty = 0
    problems = []

    for i, row in enumerate(rows, 1):
        tag = (row.get(c_idx) or i) if c_idx else i
        tex = (row.get(c_dst) or '').strip()
        if not tex:
            empty += 1
            continue

        try:
            off = int(str(row[c_off]).strip())
        except (ValueError, KeyError):
            problems.append((tag, '偏移读不出来', tex))
            skipped += 1
            continue

        src = (row.get(c_src) or '') if c_src else ''
        if c_cap and (row.get(c_cap) or '').strip():
            try:
                cap = int(str(row[c_cap]).strip())
            except ValueError:
                cap = len(src.encode(args.src_enc))
        else:
            cap = len(src.encode(args.src_enc))

        enc = tex.encode(args.dst_enc, errors='replace')

        if len(enc) > cap:
            if args.force:
                enc = enc[:cap]
            else:
                problems.append((tag, '超长 %d/%d 字节，已跳过' % (len(enc), cap), tex))
                skipped += 1
                continue

        if off < 0 or off + cap > len(data):
            problems.append((tag, '偏移越界 0x%06X' % off, tex))
            skipped += 1
            continue

        data[off:off + len(enc)] = enc
        for k in range(off + len(enc), off + cap):
            data[k] = pad
        written += 1

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, 'wb') as f:
        f.write(data)

    changed = sum(1 for a, b in zip(original, data) if a != b)

    print('  ✅ 成功写入 : %d 条' % written)
    if skipped:
        print('  🔴 跳过     : %d 条' % skipped)
    if empty:
        print('  ⬜ 空译文   : %d 条' % empty)
    print('  ✅ 共改动 %d 字节' % changed)
    print()
    print('  ✅ 输出：%s' % os.path.relpath(out_path, ROOT))

    if problems:
        print()
        print('  需要注意的条目：')
        for tag, why, tex in problems[:15]:
            print('    #%-4s %-28s %s' % (tag, why, tex[:30]))
        if skipped and not args.force:
            print()
            print('  提示：先把超长条目压短再重跑；确实压不下去就加 --force')
            print('        强行截断，但截断处可能出现半个汉字导致乱码。')

    print()
    print('  下一步：用模拟器打开汉化版看看，没问题就生成补丁发布。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
