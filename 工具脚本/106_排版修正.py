#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""106_排版修正.py —— 只改「换行控制码」，修正空行 / 孤立标点 / 短行断行。

★★ 用户硬约束：译文「原汁原文」，禁止同义压缩、改写、删字。
    本工具**只把行间隔控制码移到块尾占位**（ctrl fc / ctrl 00..，不删除），
    所有 text / punct / ff token 逐字节保持原样，译文一个字都不动。

★ 三类问题的根因（原版每个 text run 被一对 fc 包围 = 一个硬换行显示行）
  1) 译文 CSV 里某行「中文」为空（原文语气助词已并入上一行），
     emit_block 丢弃了文字，却保留了这个空行的换行控制码 → 实机出现空行。
  2) 同理，空译文行后面还跟着原版句末标点 → 标点单独占一行。
  3) 中文比日文短，但换行骨架按原文原样保留 → 短尾巴单独一行。
  另：「一」显示成下划线属字模贴底问题，由 105 号渲染器修正，本工具不管。

★ 修正规则（统一、无条件逐字例外）
  · 连续两个「行间隔单元」→ 只保留一个（消除空行）。
  · 内容段只有孤立标点 → 删掉它前面的间隔单元（接回上一行）。
  · 后段 ≤6 字宽 且 与当前行合计 ≤16 字宽，且两段都不含 ▲▼ → 合并。
    （▲▼ 是部件名控制段，白框里不显示，禁止参与合并）
  · 块首 / 块尾骨架（不足一个完整单元）一律保留；ff / 等待控制不删除。
  · STAGE00 剧情块（17~25）只修空行与孤立标点，不做短行合并，保持对白节奏。

用法: python 99_公共/工具/106_排版修正.py [镜像路径]
默认镜像: 03_洛克人8/成品_排版修正版/Rockman 8 (CN) (Track 1).bin
"""
import importlib.util as u
import os
import struct
import sys

ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
os.chdir(ROOT)
BIN = (sys.argv[1] if len(sys.argv) > 1 else
       ROOT + '/03_洛克人8/成品_排版修正版/Rockman 8 (CN) (Track 1).bin')

_sp = u.spec_from_file_location('t41', ROOT + '/99_公共/工具/41_试验版0号_合成.py')
t = u.module_from_spec(_sp)
_sp.loader.exec_module(t)
sc = t.sc
sc.BIN = BIN
_sp2 = u.spec_from_file_location('ps1', ROOT + '/99_公共/工具/31_PS1扇区校验.py')
ps1 = u.module_from_spec(_sp2)
_sp2.loader.exec_module(ps1)

MAXW = 16.0            # 单行最大全角字宽（原版最长日文行 18，取 16 留余量）
SHORT = 6.0            # 「短尾巴」阈值
HALF = {0xa1, 0xae, 0xb2, 0x97, 0x98, 0x99, 0x9a, 0x9b}  # BOSS/数字 半角
ARROW = {0xba, 0xc3}   # ▲ ▼（部件名控制段）

# (文件, 区偏移, 块数, 允许短行合并, 写入上界模式)
# 上界与 97 号完全一致：STAGE00 从 +0x900 找连续零，LABO 固定 +0x800，
# 10 个 STAGE 从 +0x800 找连续零。上界取错会把区尾 4bpp 图形误当文本。
REGIONS = [
    ('STDATA/STAGE00.PAC', 0x26000, 26, True, 's00'),
    ('STDATA/LABO.PAC', 0x0E800, 25, True, 'labo'),
]
for nm, base in (('STAGE01', 0x4e800), ('STAGE02', 0x1f000),
                 ('STAGE02B', 0x3a000), ('STAGE03', 0x1d800),
                 ('STAGE03B', 0x36800), ('STAGE04', 0x22800),
                 ('STAGE04B', 0x29000), ('STAGE05', 0x27800),
                 ('STAGE05B', 0x33000), ('STAGE06', 0x22800)):
    REGIONS.append(('STDATA/%s.PAC' % nm, base, 17, True, 'stg'))


def region_cap(pac, base, mode):
    if mode == 'labo':
        return base + 0x800
    p = base + (0x900 if mode == 's00' else 0x800)
    while p < len(pac) and pac[p] == 0:
        p += 1
    return min(p, base + 0x1000)

FILES = {n: (l, z) for n, l, z in sc.list_files()}


def is_gap(tok):
    """行间隔 ctrl：fc 或全 00 串（不含 ff）"""
    return tok[0] == 'ctrl' and (tok[1] == b'\xfc' or set(tok[1]) == {0})


def ser(toks):
    """parse_region 的 token 是 (kind,val,off) 三元组；serialize 只吃二元组。"""
    return bytes(t.serialize([(k, v) for k, v, o in toks]))


def content_width(toks):
    w = 0.0
    arrow = False
    for k, v, o in toks:
        if k == 'text':
            for b in v:
                w += 0.6 if b in HALF else 1.0
                if b in ARROW:
                    arrow = True
        elif k == 'punct':
            w += 1.0
            if v in ARROW:
                arrow = True
    return w, arrow


def split_units(run):
    """把一段连续 gap ctrl 拆成「行间隔单元」。
       一个完整单元 = [fc, (00..)*, fc]，含两个 fc。
       返回 [(单元token索引列表, 是否完整)]；块首/块尾不足两 fc 的返回不完整。"""
    units, cur, nfc = [], [], 0
    for idx in run:
        tokidx = idx
        cur.append(tokidx)
        if TOKS[tokidx][1] == b'\xfc':
            nfc += 1
            if nfc == 2:
                units.append((cur, True))
                cur, nfc = [], 0
    if cur:
        units.append((cur, False))
    return units


def layout_block(toks, allow_merge, tag, log):
    """返回 (新 toks, 删除的 token 数)。"""
    global TOKS
    TOKS = toks
    n = len(toks)
    # 切成 内容段 / 间隔段
    segs = []          # ('c'|'g', [token idx...])
    i = 0
    while i < n:
        g = is_gap(toks[i])
        j = i
        while j < n and is_gap(toks[j]) == g:
            j += 1
        segs.append(('g' if g else 'c', list(range(i, j))))
        i = j

    drop = set()
    # 按序处理：维护「当前显示行累积宽度」，遇到保留的间隔才重置
    cur_w, cur_arrow = 0.0, False
    first_c = True
    for k, (kind, idxs) in enumerate(segs):
        if kind == 'c':
            w, ar = content_width([toks[x] for x in idxs])
            if first_c:
                cur_w, cur_arrow, first_c = w, ar, False
            continue
        # --- gap 段 ---
        units = split_units(idxs)
        complete = [un for un, ok in units if ok]
        if not complete:
            continue                       # 块首/块尾骨架，保留
        # 下一个内容段（可能为 None = 块尾）
        nxt = segs[k + 1][1] if k + 1 < len(segs) and segs[k + 1][0] == 'c' else []
        nxt_toks = [toks[x] for x in nxt]
        w_next, ar_next = content_width(nxt_toks)

        if len(complete) >= 2:
            # 空译文留下的重复间隔：只保留第一个单元，其余整单元删除
            for un in complete[1:]:
                drop.update(un)
            # 不完整尾部单元不动
            cur_w, cur_arrow = w_next, ar_next
            log.append('%s 消除空行（连续 %d 个行间隔 → 1 个）'
                       % (tag, len(complete)))
            continue

        # 恰好一个完整单元
        is_punct_only = bool(nxt_toks) and all(
            x[0] == 'punct' for x in nxt_toks)
        if is_punct_only:
            drop.update(complete[0])
            log.append('%s 孤立标点接回上一行' % tag)
            continue
        if (allow_merge and nxt_toks and w_next <= SHORT
                and cur_w + w_next <= MAXW
                and not cur_arrow and not ar_next):
            drop.update(complete[0])
            cur_w += w_next
            log.append('%s 合并短行（累积 %.1f 字宽）' % (tag, cur_w))
            continue
        cur_w, cur_arrow = w_next, ar_next

    kept = [tok for i, tok in enumerate(toks) if i not in drop]
    # ★★ 关键修正（2026-11-09 用户实机反馈）：行间隔**不能真删**，必须移到块尾占位。
    # 引擎白框按固定行数渲染；块内 fc 变少后行数不够，解析器会越过块尾
    # 继续读下一个部件说明块，把它的第一行画到白框外面（串块）。
    # 移到块尾后：块内排版仍然紧凑（消除空行 / 接回标点 / 合并短行全部保留），
    # 块尾用等量空行补足行数，引擎读满即停，不再读下一块。
    # 块尾原有的终止骨架（fc + 00..）必须留在最后，不能插到它后面。
    k = len(kept)
    while k > 0 and is_gap(kept[k - 1]):
        k -= 1
    head, tail = kept[:k], kept[k:]
    moved = [tok for i, tok in enumerate(toks) if i in drop]
    return head + moved + tail, len(drop)


def rewrite_region(pac, base, nblk, do_plot, cap, log, label):
    ptrs, blocks, last = t.parse_region(pac, base, cap)
    assert len(blocks) == nblk, '%s 块数 %d != %d' % (label, len(blocks), nblk)
    new_blocks, removed = [], 0
    for bi, toks in enumerate(blocks):
        allow = do_plot and not (label == 'STAGE00' and bi >= 17)
        nt, k = layout_block(toks, allow, '%s 块%-2d' % (label, bi), log)
        # ★ 文字一字未改：非 gap 的 token 序列必须逐字节一致
        a = ser([x for x in toks if not is_gap(x)])
        b = ser([x for x in nt if not is_gap(x)])
        assert a == b, '%s 块%d 文字被改动!' % (label, bi)
        new_blocks.append(nt)
        removed += k
    body = bytearray()
    offs = []
    for nt in new_blocks:
        offs.append(len(body))
        body += ser(nt)
    tbl = struct.pack('<H', nblk * 2)
    for i in range(1, nblk):
        tbl += struct.pack('<H', offs[i] + nblk * 2)
    region = tbl + body
    assert len(region) <= cap - base, '%s 超容量 %d > %d' % (
        label, len(region), cap - base)
    region += b'\x00' * (cap - base - len(region))
    chk = struct.unpack_from('<%dH' % nblk, region, 0)
    for i in range(nblk):
        s = chk[i]
        want = ser(new_blocks[i])
        assert bytes(region[s:s + len(want)]) == want, \
            '%s 块%d 指针校验失败' % (label, i)
    pac[base:cap] = region
    print('  %-24s %2d 块，移 %3d 个行间隔到块尾，新文本 %d B / 容量 %d B'
          % (label, nblk, removed, len(body), cap - base), flush=True)
    return removed


def main():
    log = []
    patches = {}
    total = 0
    for name, base, nblk, do_plot, mode in REGIONS:
        lba, sz = FILES[name]
        pac = bytearray(sc.read_at(BIN, lba, sz))
        old = bytes(pac)
        label = name.split('/')[-1].replace('.PAC', '')
        cap = region_cap(pac, base, mode)
        total += rewrite_region(pac, base, nblk, do_plot, cap, log, label)
        for i in range(0, len(pac), 2048):
            chunk = bytes(pac[i:i + 2048])
            if chunk == old[i:i + 2048]:
                continue
            sec = lba + i // 2048
            if sec not in patches:
                with open(BIN, 'rb') as f:
                    f.seek(sec * 2352 + 24)
                    patches[sec] = bytearray(f.read(2048))
            off = i % 2048
            patches[sec][off:off + len(chunk)] = chunk

    with open(BIN, 'r+b') as out:
        for sec, data in sorted(patches.items()):
            out.seek(sec * 2352 + 24)
            out.write(bytes(data))
        for sec in sorted(patches):
            out.seek(sec * 2352)
            s = bytearray(out.read(2352))
            assert s[15] == 2 and not (s[18] & 0x20), '扇区 %d 非 form1' % sec
            ps1.fix_sector(s)
            out.seek(sec * 2352)
            out.write(bytes(s))
    print('\n[image] 共移动 %d 个行间隔到块尾，改写 %d 扇区，EDC/ECC 已重算'
          % (total, len(patches)), flush=True)

    # 回读自检：所有区文字与修正前逐字节一致（本工具内已逐块断言），
    # 此处再独立解码一次，确认 13 区文本仍完整
    sc.BIN = BIN
    ok = 0
    for name, base, nblk, _, mode in REGIONS:
        lba, sz = FILES[name]
        p2 = bytearray(sc.read_at(BIN, lba, sz))
        cap = region_cap(p2, base, mode)
        _, blocks, _ = t.parse_region(p2, base, cap)
        assert len(blocks) == nblk
        ok += nblk
    print('[check] %d 区 / %d 块回读全部通过；文字未改，控制码仅移位'
          % (len(REGIONS), ok), flush=True)

    rep = BIN.replace('(Track 1).bin', '排版修正清单.txt')
    with open(rep, 'w', encoding='utf-8') as f:
        f.write('《洛克人8》排版修正清单\n')
        f.write('=' * 60 + '\n')
        f.write('把多余的换行控制码移到块尾占位（不删除），\n')
        f.write('所有文字 / 标点 / 音效控制逐字节保持原样。\n')
        f.write('译文「原汁原文」，一字未改、未压缩、未删减。\n\n')
        f.write('单行上限 %.0f 全角字宽；短尾巴阈值 %.0f；\n' % (MAXW, SHORT))
        f.write('剧情块（STAGE00 块17~25）不做短行合并，保持对白节奏。\n\n')
        for line in log:
            f.write('  ' + line + '\n')
        f.write('\n共 %d 处修正，%d 个扇区改写。\n' % (len(log), len(patches)))
    print('[done] 清单 → %s' % rep, flush=True)


if __name__ == '__main__':
    main()
