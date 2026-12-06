#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""97_原汁原文版1_合成.py —— 原汁原文译文 + 分区码表（零扩容）

★★ 用户硬约束（2026-11-07）：译文禁止同义压缩，必须用 翻译/*_译文.csv 原始版。
原始译文并集 234 汉字 > 单份字库上限 ~208 格 → 不能一张表走天下。
但 8f 已证「字库按场景重灌」：标题/菜单=LABO.PAC@0x39800，关卡内=COMNCHAR.PAC@0x2b000。

★ 分区码表设计（本工具核心）
  字集按内容拆：
    P 部件说明（STAGE00 偏移 < 0x26479）= 139 字
    S 开场剧情（STAGE00 偏移 >= 0x26479）= 115 字
    L 研究所 LABO                        = 161 字
    setA = S              （COMNCHAR 字库，关卡内剧情）
    setB = L ∪ P          （LABO 字库，研究所 + 部件说明）= 170 字
  两张码表共享同一批码位（41 号的 170 格）：
    · 公共字 C = setA ∩ setB  → 前 |C| 格，两份字库画相同的字
    · 专属字 A\\C、B\\C       → 共用剩下的格，两份字库在这些格上画不同的字
    · 固定符号（FIXED）与 ▲  → 两份字库码位/字形都相同
  码位需求 = |C| + max(|A\\C|, |B\\C|) = 51 + 119 = 170 格，正好装下。

  文本按显示场景分别编码：
    STAGE00 块 0-16（部件说明）→ mapB ；块 17+（开场剧情）→ mapA
    LABO 全部                → mapB
    10 个 STAGE 的部件说明     → mapB
  ⚠ 假设：部件说明在 LABO/菜单场景显示、剧情在关卡内显示。
     若实机 QA 发现部件说明乱码，说明假设不成立 → 需回到扩容路线。
     （部件说明若真在关卡内，COMNCHAR 需 |P∪S|=217 字 > 208 格，物理上零扩容不可能）

★ 与 41 号工具的差异
  · 译文 CSV 换成原始版（并补 v2 独有的一条 @0x26760「……人！」，非压缩改写）
  · patch_font 改成两份字库写不同字模
  · STAGE00 重编码改成「按块选码表」
  · 其余（字模渲染、指针表重组、骨架校验、EDC/ECC、cue）全部复用 41 号

用法: python 97_原汁原文版1_合成.py
"""
import os
import csv
import json
import struct
import importlib.util
from collections import Counter

ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
OUT_DIR = os.environ.get('MM8_OUT', '03_洛克人8/成品_原汁原文版1')
os.environ['MM8_OUT'] = OUT_DIR
os.chdir(ROOT)

_spec = importlib.util.spec_from_file_location('t41', ROOT + '/99_公共/工具/41_试验版0号_合成.py')
t = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(t)

CUT = 0x26479
DBG = ROOT + '/03_洛克人8/_dbg/mm8'


def load_orig(rel):
    tr = {}
    with open(ROOT + '/' + rel, encoding='utf-8-sig') as fh:
        for r in csv.DictReader(fh):
            tr[int(r['偏移'], 16)] = r['中文'] or ''
    return tr


HAN = lambda s: {c for c in s if 0x3400 <= ord(c) <= 0x9FFF}


def build_maps():
    trans00 = load_orig('03_洛克人8/翻译/STAGE00_剧情与部件_译文.csv')
    trans00[0x26760] = '……人！'          # v2 补译，非同义压缩，保留
    transL = load_orig('03_洛克人8/翻译/LABO_研究所_译文.csv')

    P, S = set(), set()
    for off, txt in trans00.items():
        (P if off < CUT else S).update(HAN(txt))
    L = set()
    for txt in transL.values():
        L.update(HAN(txt))

    setA, setB = S, L | P
    common = setA & setB
    a_only, b_only = setA - setB, setB - setA
    print('[map] P部件=%d S剧情=%d L研究所=%d | setA=%d setB=%d 公共=%d A专属=%d B专属=%d'
          % (len(P), len(S), len(L), len(setA), len(setB), len(common), len(a_only), len(b_only)))

    freq = Counter()
    for txt in list(trans00.values()) + list(transL.values()):
        for c in txt:
            freq[c] += 1
    order = lambda s: sorted(s, key=lambda c: (-freq[c], c))

    cells = list(range(0x01, 0x94)) + list(range(0xCA, 0xE0)) + [0xBC]   # 170 格
    zone = cells[len(common):]
    need = len(common) + max(len(a_only), len(b_only))
    print('[map] 可用汉字格 %d，公共 %d + 专属区 %d，需求 %d → %s'
          % (len(cells), len(common), len(zone), need, 'OK' if need <= len(cells) else '★不足'))
    if need > len(cells):
        raise SystemExit('码位不足，需扩容')

    mapA, mapB = dict(t.FIXED), dict(t.FIXED)
    for ch, cell in zip(order(common), cells[:len(common)]):
        mapA[ch] = mapB[ch] = cell
    for ch, cell in zip(order(a_only), zone):
        mapA[ch] = cell
    for ch, cell in zip(order(b_only), zone):
        mapB[ch] = cell
    for ch, cell in t.SPECIAL_REDRAW.items():
        mapA[ch] = mapB[ch] = cell

    # 终检: 每个字集的字都必须在对应表里
    for name, s, m in (('A/剧情', setA, mapA), ('B/研究所+部件', setB, mapB)):
        miss = s - set(m)
        if miss:
            raise SystemExit('码表 %s 缺字 %d: %s' % (name, len(miss), ''.join(sorted(miss))))
        print('[map] 码表 %s: %d 汉字 + %d 固定项 → 全部覆盖 ✓'
              % (name, len(s), len(set(m) - s)))
    with open(DBG + '/hack_chartable_A.json', 'w', encoding='utf-8') as f:
        json.dump({'ch2cell': mapA}, f, ensure_ascii=False, indent=1)
    with open(DBG + '/hack_chartable_B.json', 'w', encoding='utf-8') as f:
        json.dump({'ch2cell': mapB}, f, ensure_ascii=False, indent=1)
    return trans00, transL, mapA, mapB


def redraw_of(m):
    return {cell: ch for ch, cell in m.items()
            if 0x3400 <= ord(ch) <= 0x9FFF or ch in t.SPECIAL_REDRAW}


def patch_font2(bufs, redrawA, redrawB):
    files_all = {n: (l, s) for n, l, s in t.sc.list_files()}
    for name, fbase, rd in (('STDATA/COMNCHAR.PAC', t.FONT_BASE, redrawA),
                            ('STDATA/LABO.PAC', 0x39800, redrawB)):
        buf = bufs.get(name)
        if buf is None:
            lba, sz = files_all[name]
            bufs[name] = bytearray(t.sc.read_at(t.sc.BIN, lba, sz))
            buf = bufs[name]
        for cell, ch in rd.items():
            rows = t.render_char(ch, thin=(ch not in t.SPECIAL_REDRAW))
            band, c = divmod(cell, 16)
            base = fbase + band * 0x800 + c * 8
            for r in range(16):
                buf[base + r * 128: base + r * 128 + 8] = rows[r]
        print('[font] %s @%#x 重绘 %d 格' % (name, fbase, len(rd)))
    # 两份字库必须不同（分区码表生效的直接证据）
    a = bytes(bufs['STDATA/COMNCHAR.PAC'][t.FONT_BASE:t.FONT_BASE + 0x7000])
    b = bytes(bufs['STDATA/LABO.PAC'][0x39800:0x39800 + 0x7000])
    print('[font] 两份字库逐字节相同? %s (应为 False)' % (a == b))
    assert a != b, '分区码表未生效：两份字库内容相同'
    return redrawA, redrawB


def rebuild_region2(buf, base, trans, cellmap, cap_end):
    """与 41 号 rebuild_region 相同，唯一差异：emit_block 的码表按「块号」动态选
       STAGE00 实测块边界：0-16 部件说明(起@0x26034..0x26433)，17-25 开场剧情(起@0x26462)，
       块 17 起点 0x26462 早于剧情首句 0x26479，因此不能按块起始偏移判断，必须按块号。"""
    ptrs, blocks, last = t.parse_region(buf, base, cap_end)
    new_blocks = []
    bad = 0
    for bi, toks in enumerate(blocks):
        m = cellmap(bi)
        ntoks, dropped = t.emit_block(toks, trans, m, tag='区@%#x 块%d' % (base, bi))
        so = [(k, bytes(v)) for k, v, o in toks if k in ('ff', 'ctrl')]
        sn = [(k, bytes(v)) for k, v in ntoks if k in ('ff', 'ctrl')]
        if so != sn:
            bad += 1
            print('  !! 区@%#x 块%d 控制骨架不一致!' % (base, bi))
        new_blocks.append(ntoks)
    if not bad:
        print('  [骨架] 区@%#x: %d 块控制结构全部保留 ✓' % (base, len(blocks)))
    nptr = len(ptrs)
    body = bytearray()
    offsets = []
    for ntoks in new_blocks:
        offsets.append(len(body))
        body += t.serialize(ntoks)
    tbl = struct.pack('<H', nptr * 2)
    for i in range(1, nptr):
        tbl += struct.pack('<H', offsets[i] + nptr * 2)
    region = tbl + body
    cap = cap_end - base
    if len(region) > cap:
        raise SystemExit('区 @%#x 超容量: %d > %d' % (base, len(region), cap))
    region += b'\x00' * (cap - len(region))
    chk = struct.unpack_from('<%dH' % nptr, region, 0)
    for i in range(nptr):
        s = chk[i]
        e = chk[i + 1] if i + 1 < nptr else len(region)
        want = t.serialize(new_blocks[i])
        got = bytes(region[s:min(s + len(want), e)] if i + 1 < nptr else region[s:s + len(want)])
        if got != want:
            raise SystemExit('区@%#x 块%d 表指针校验失败 (ptr=%#x)' % (base, i, s))
    print('  区@%#x: %d 块, 新文本 %d B (容量 %d B)' % (base, nptr, len(body), cap))
    return region


def do_text2(bufs, trans00, transL, mapA, mapB):
    files_all = {n: (l, s) for n, l, s in t.sc.list_files()}
    # ---- STAGE00: 块起点 < CUT 用 mapB(部件说明), >= CUT 用 mapA(剧情) ----
    b = bufs['STDATA/STAGE00.PAC']
    p = 0x26000 + 0x900
    while p < len(b) and b[p] == 0:
        p += 1
    cap = min(p, 0x26000 + 0x1000)
    region = rebuild_region2(b, 0x26000, trans00,
                            lambda bi: mapB if bi < 17 else mapA, cap)
    b[0x26000:cap] = region

    # ---- LABO: 全部 mapB ----
    b = bufs['STDATA/LABO.PAC']
    region = t.rebuild_region(b, 0x0E800, transL, mapB, 0xF000)
    b[0x0E800:0xF000] = region

    # ---- 10 个 STAGE: 部件说明全部 mapB ----
    orig00 = bytes(t.sc.read_at(t.sc.BIN, files_all['STDATA/STAGE00.PAC'][0],
                               files_all['STDATA/STAGE00.PAC'][1]))
    _, oblocks, _ = t.parse_region(orig00, 0x26000, 0x27000)
    parts_trans = []
    for bi in range(17):
        runs = [(off, trans00[off]) for kind, val, off in oblocks[bi]
                if kind == 'text' and trans00.get(off) is not None]
        parts_trans.append(runs)
    for name, (base, src) in t.REGIONS.items():
        if src != '@parts':
            continue
        bb = bufs[name]
        p = base + 0x800
        while p < len(bb) and bb[p] == 0:
            p += 1
        cap_end = min(p, base + 0x1000)
        raw = bytes(t.sc.read_at(t.sc.BIN, files_all[name][0], files_all[name][1]))
        nblk = raw[base] // 2
        if raw[base + nblk * 2: base + nblk * 2 + 0x42E] != orig00[0x26034:0x26034 + 0x42E]:
            raise SystemExit('%s 部件说明区与 STAGE00 不一致!' % name)
        new_body = bytearray()
        new_offs = []
        for bi in range(17):
            new_offs.append(len(new_body))
            ntoks, dropped = t.emit_block(oblocks[bi], dict(parts_trans[bi]), mapB,
                                          tag='%s 块%d' % (name, bi))
            new_body += t.serialize(ntoks)
        tbl = struct.pack('<H', nblk * 2)
        for i in range(1, nblk):
            tbl += struct.pack('<H', new_offs[i] + nblk * 2)
        region = tbl + new_body
        if len(region) > cap_end - base:
            raise SystemExit('%s 超容量' % name)
        region += b'\x00' * (cap_end - base - len(region))
        chk = struct.unpack_from('<%dH' % nblk, region, 0)
        for i in range(nblk):
            s = chk[i]
            e = chk[i + 1] if i + 1 < nblk else len(new_body) + nblk * 2
            want = bytes(new_body[new_offs[i]:new_offs[i + 1] if i + 1 < nblk else len(new_body)])
            if bytes(region[s:s + (e - s)]) != want:
                raise SystemExit('%s 块%d 表指针校验失败' % (name, i))
        bb[base:cap_end] = region
        print('  %s: 原汁原文部件说明已移植 (%d B)' % (name, len(new_body)))
    return bufs


def main():
    files_all, bufs = t.load_files()
    trans00, transL, mapA, mapB = build_maps()
    rA, rB = redraw_of(mapA), redraw_of(mapB)
    patch_font2(bufs, rA, rB)
    do_text2(bufs, trans00, transL, mapA, mapB)
    t.do_image(bufs, files_all)
    print('OK 原汁原文版1 → ' + OUT_DIR)


if __name__ == '__main__':
    main()
