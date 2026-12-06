#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""98_原汁原文版校验.py —— 从成品镜像回读，验证「原汁原文 + 分区码表」确实落盘

A. 两份字库必须不同（分区码表生效的直接证据）
B. 反向解码各文本区，打印实际会显示的中文，抽查是否与原始译文逐字一致
C. 改动的扇区 EDC/ECC 终检
D. 生成 显示文本清单.txt（严格截断 + 重复区折叠 + 异常自检）

★ 2026-11-07 修正（用户发现清单第 17 项出现大量重复字）
  根因：41 号 parse_region 的 `last` = 「扫描范围内最后一个非零字节 + 1」，
  旧版 98 号对 STAGE 系传入 hard_end = base+0x1000，把区尾的**图形/贴图数据**
  也算进最后一块，逐字节按码表映射成汉字（0x66→快 / 0x11→到 / 0x33→新 /
  0x44→卡，恰好是那些反复出现的字）。
  修法：hard_end 改用 97 号合成器写入文本区时的同一上界
        （从 base+probe 起找首个非零字节，其后的区尾残留不属于文本）。
  实证：成品 vs 原版差异只在 base+2 .. base+0x44A（= 指针表 + 17 块译文），
        区尾残留 1326~2013 B 逐字节完全一致，游戏不会读到，镜像安全。

★ 重复区说明（用户问「从 STAGE01 开始都是重复的」）
  11 个 STAGE 区在原版里**共用同一份部件说明**，97 号把同一份译文写了 11 处。
  所以内容重复是真实数据、不是 bug；但清单逐区重列 10 遍纯属冗余，
  现折叠为「一句引用 + 逐区 17/17 一致性校验表」，有差异才展开明细。

用法: python 98_原汁原文版校验.py [成品Track1.bin]
"""
import os
import sys
import json
import importlib.util
from collections import Counter

ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
os.chdir(ROOT)
OUT = sys.argv[1] if len(sys.argv) > 1 else ROOT + '/03_洛克人8/成品_原汁原文版1/Rockman 8 (CN) (Track 1).bin'

sp = importlib.util.spec_from_file_location('t41', ROOT + '/99_公共/工具/41_试验版0号_合成.py')
t = importlib.util.module_from_spec(sp)
sp.loader.exec_module(t)
sc = t.sc

sp31 = importlib.util.spec_from_file_location('ps1', ROOT + '/99_公共/工具/31_PS1扇区校验.py')
ps1 = importlib.util.module_from_spec(sp31)
sp31.loader.exec_module(ps1)

FILES = {n: (l, s) for n, l, s in sc.list_files()}
SEC = 2352
ORIG = ROOT + '/03_洛克人8/原版/Rockman 8 - Metal Heroes (Japan) (Track 1).bin'


def read_file(path, name):
    lba, sz = FILES[name]
    return bytes(sc.read_at(path, lba, sz))


def cells_of(tag):
    m = json.load(open(ROOT + '/03_洛克人8/_dbg/mm8/hack_chartable_%s.json' % tag,
                      encoding='utf-8'))['ch2cell']
    return {int(v) if isinstance(v, int) else int(v, 16): k for k, v in m.items()}


def write_end(buf, base, probe):
    """97 号合成器写文本区时的上界：base+probe 之后首个非零字节。
       其后的区尾残留（图形/贴图数据）不是文本，不能参与解码。"""
    p = base + probe
    while p < base + 0x1000 and p < len(buf) and buf[p] == 0:
        p += 1
    return min(p, base + 0x1000)


def decode_region(buf, base, hard_end, pick):
    """按指针表切块 + 严格上界，返回解码出的句子列表"""
    ptrs, blocks, last = t.parse_region(buf, base, hard_end)
    lines = []
    for bi, toks in enumerate(blocks):
        cm = pick(bi)
        s = ''
        for kind, val, off in toks:
            if kind == 'text':
                s += ''.join(cm.get(x, '') for x in val)
            elif kind == 'punct':
                s += t.MAPPED_PUNCT.get(val, '')
        if s.strip():
            lines.append(s)
    return lines, len(ptrs), last


def max_run(s):
    """最长连续相同汉字，用于识别「把图形数据当文本」的越界乱码"""
    best = run = 0
    prev = ''
    for c in s:
        if c == prev and '\u4e00' <= c <= '\u9fff':
            run += 1
        else:
            run = 1
        best = max(best, run)
        prev = c
    return best


def main():
    A, B = cells_of('A'), cells_of('B')

    print('== A 两份字库 ==')
    com = read_file(OUT, 'STDATA/COMNCHAR.PAC')[t.FONT_BASE:t.FONT_BASE + 0x7000]
    lab = read_file(OUT, 'STDATA/LABO.PAC')[0x39800:0x39800 + 0x7000]
    diff = sum(1 for a, b in zip(com, lab) if a != b)
    print('  COMNCHAR/LABO 字库不同字节 %d / %d → 分区码表 %s'
          % (diff, len(com), '已生效 ✓' if diff > 0 else '★未生效'))

    print()
    print('== B 反向解码（游戏实际会显示的中文）==')
    # (label, 文件名, 区基址, 写入上界探针, 选表函数, 是否重复区)
    jobs = [
        ('STAGE00', 'STDATA/STAGE00.PAC', 0x26000, 0x900,
         lambda bi: B if bi < 17 else A, False),
        ('LABO', 'STDATA/LABO.PAC', 0x0E800, None, lambda bi: B, False),
    ]
    for name, (base, src) in t.REGIONS.items():
        if src == '@parts':
            jobs.append((name.split('/')[-1], name, base, 0x800,
                         lambda bi: B, True))

    decoded, tail_report = {}, []
    for label, fname, base, probe, pick, is_dup in jobs:
        buf = read_file(OUT, fname)
        hard_end = write_end(buf, base, probe) if probe is not None else base + 0x800
        lines, nblk, last = decode_region(buf, base, hard_end, pick)
        decoded[label] = lines
        print('  %-18s %2d 块, 解码 %2d 句, 上界 %#x (末块尾 %#x)'
              % (label, nblk, len(lines), hard_end, last))
        if label in ('STAGE00', 'LABO'):
            for x in lines[:3]:
                print('      %s' % x)
            print('      ...')
            for x in lines[-2:]:
                print('      %s' % x)
        # 区尾残留（非文本）完整性
        o = read_file(ORIG, fname)
        tail_o, tail_n = o[hard_end:base + 0x1000], buf[hard_end:base + 0x1000]
        if tail_o:
            tail_report.append((label, len(tail_o), tail_o == tail_n))

    print()
    print('== B2 异常自检 ==')
    all_lines = [s for v in decoded.values() for s in v]
    longest = max(len(s) for s in all_lines)
    runs = max((max_run(s), lbl, s[:30]) for lbl, v in decoded.items() for s in v)
    bad = [(lbl, s) for lbl, v in decoded.items() for s in v if max_run(s) >= 8 or len(s) > 200]
    print('  共 %d 句，最长单行 %d 字，最长连续相同汉字 %d（%s…）'
          % (len(all_lines), longest, runs[0], runs[2]))
    print('  疑似越界乱码行 %d → %s'
          % (len(bad), '通过 ✓' if not bad else '★失败：' + str([(x[0], x[1][:20]) for x in bad])))
    print('  区尾非文本残留 %d 区，成品与原版逐字节一致 %s'
          % (len(tail_report), '✓' if all(x[2] for x in tail_report) else '★有改动'))
    for lbl, n, ok in tail_report:
        print('     %-18s %4d B  %s' % (lbl, n, '一致 ✓' if ok else '★被改动'))

    print()
    print('== C 改动扇区 EDC/ECC 终检 ==')
    names = ['STDATA/COMNCHAR.PAC', 'STDATA/LABO.PAC'] + list(t.REGIONS)
    edited, bad_edc = 0, 0
    for name in names:
        lba, sz = FILES[name]
        o = read_file(ORIG, name)
        n = read_file(OUT, name)
        for i in range(0, sz, 2048):
            if n[i:i + 2048] != o[i:i + 2048]:
                sec = lba + i // 2048
                edited += 1
                with open(OUT, 'rb') as f:
                    f.seek(sec * SEC)
                    sb = f.read(SEC)
                chk = bytearray(sb)
                ps1.fix_sector(chk)
                if bytes(chk) != sb:
                    bad_edc += 1
                    print('  ! LBA%d EDC 不符' % sec)
    print('  差异扇区 %d 个，EDC 不符 %d 个 → %s'
          % (edited, bad_edc, '通过 ✓' if bad_edc == 0 else '★失败'))

    # ---- D 导出清单 ----
    exp = os.path.join(os.path.dirname(OUT), '显示文本清单.txt')
    dup_labels = [j[0] for j in jobs if j[5]]
    ref = decoded['STAGE00'][:17]
    with open(exp, 'w', encoding='utf-8') as f:
        build = os.path.basename(os.path.dirname(OUT))
        f.write('《洛克人8》%s —— 成品镜像反向解码的实际显示文本\n' % build)
        f.write('（用于核对译文未被同义压缩；严格按文本区指针表 + 写入上界截断，区尾图形数据不参与解码）\n')
        f.write('（11 个 STAGE 区共用同一份部件说明，属原版设计，故折叠为引用 + 一致性校验，不再重复罗列）\n\n')
        for label, nblk_label in (('STAGE00', '部件说明 17 条 + 开场剧情'), ('LABO', '研究所')):
            f.write('===== %s（%s，共 %d 条）=====\n' % (label, nblk_label, len(decoded[label])))
            for i, s in enumerate(decoded[label]):
                f.write('%2d. %s\n' % (i + 1, s))
            f.write('\n')

        f.write('===== 10 个 STAGE 区（STAGE01/02/02B/03/03B/04/04B/05/05B/06）=====\n')
        f.write('内容 = 上表 STAGE00 前 17 条「部件说明」，逐字一致；原版即共用同一份文本。\n')
        f.write('逐区反向解码一致性校验：\n')
        inconsistent = []
        for lbl in dup_labels:
            got = decoded[lbl]
            ok = got == ref
            f.write('  %-18s %2d 条 / 参照 17 条  %s\n'
                    % (lbl, len(got), '逐字一致 ✓' if ok else '★有差异'))
            if not ok:
                inconsistent.append(lbl)
        f.write('结论：10 个区共 %d 条显示文本，均为同一份部件说明，无独立文本。\n'
                % sum(len(decoded[l]) for l in dup_labels))
        if inconsistent:
            f.write('\n★ 以下区存在差异，展开明细：\n')
            for lbl in inconsistent:
                f.write('----- %s -----\n' % lbl)
                for i, s in enumerate(decoded[lbl]):
                    f.write('%2d. %s\n' % (i + 1, s))
        f.write('\n')

        f.write('===== 自检 =====\n')
        f.write('  共 %d 句；最长单行 %d 字；最长连续相同汉字 %d\n'
                % (len(all_lines), longest, runs[0]))
        f.write('  疑似越界乱码行 %d → %s\n' % (len(bad), '通过 ✓' if not bad else '★失败'))
        f.write('  区尾非文本残留 %d 区，成品 = 原版、未被改动且不会显示 %s\n'
                % (len(tail_report), '✓' if all(x[2] for x in tail_report) else '★'))
        f.write('  注：旧版清单把区尾 4bpp 图形数据（0x66/0x11/0x33/0x44…）误当文本解码，\n')
        f.write('      产生「快/到/新/卡」等大量重复字；本版已修正，镜像本身从未出错。\n')
    print()
    print('  显示文本清单 → ' + exp)


if __name__ == '__main__':
    main()
