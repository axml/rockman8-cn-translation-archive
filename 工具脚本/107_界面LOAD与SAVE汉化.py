#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""107_界面LOAD与SAVE汉化.py —— 第三轮：汉化 LOAD / SAVE 页界面词条。

★★ 用户硬约束：译文「原汁原文」，禁止同义压缩、改写、删字。
    本工具不截断任何译文；译文比日文短的链，多余字符位一律填「空白格」占位，
    保持记录条数 / dx / dy / 属性逐字节不变。

★ 取证结论（2026-11-10 哨兵实验）
  · OPTION / LOAD / SAVE 页文字 = 「逐字符 4 字节记录表」+「独立界面日文字库」。
    把 LABO.PAC @0xa58c 记录链码位全改 0x00，实机问句立刻变成「あああ…」；
    改 0x20 则变成「むむむ…」→ 记录表确为文字来源，且用的是第三套日文字库。
  · 界面日文字库只有两份完全相同的副本：
      STDATA/OVER.PAC @0xc000   /   STDATA/LABO.PAC @0x50800
    0x7000 B = 224 行 x 128B = 16 列 x 14 带 = 224 格，4bpp，nib0 透明。
  · 记录表在 LABO.PAC @0xa1d0..0xacf4（58 条真实词条链），
    OVER.PAC 里另有一份码流完全相同的副本（@0xc9c 起）。
  · 运行时 RAM / VRAM 中均无该字库的线性副本（CPU 软件渲染，开机重排），
    故必须改盘；改即时存档做热补丁无效。
  · OPTION 设置页菜单文字是烘焙贴图，不在记录表内，本工具不处理。

★ 技术方案
  79 个不同汉字 → 分配记录表未使用的空闲码位（85 个可用，留 1 个作空白格）；
  用 105 号统一字模渲染器（simsun 12px 点阵 / 纯 nib7）重绘两份界面字库；
  逐条改写记录表码位，数字 1/2/3、↑、？ 复用原版码位，按钮图标原样保留。
  只改「记录第 1 字节」，attr/dx/dy 完全不动，链长完全不动。

用法: python 99_公共/工具/107_界面LOAD与SAVE汉化.py [源Track1] [输出目录]
默认源: 03_洛克人8/成品_排版修正版/Rockman 8 (CN) (Track 1).bin
默认输出: 03_洛克人8/成品_界面汉化版/
"""
import csv
import importlib.util as u
import os
import shutil
import sys
from collections import defaultdict

ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
os.chdir(ROOT)
SRC = (sys.argv[1] if len(sys.argv) > 1 else
       ROOT + '/03_洛克人8/成品_排版修正版/Rockman 8 (CN) (Track 1).bin')
OUT_DIR = (sys.argv[2] if len(sys.argv) > 2 else
           ROOT + '/03_洛克人8/成品_界面汉化版')
CSV_PATH = ROOT + '/03_洛克人8/翻译/界面菜单_LOAD与SAVE_完整译文.csv'
SRC_DIR = os.path.dirname(SRC)

_sp = u.spec_from_file_location('sc', ROOT + '/99_公共/工具/35_文本区全盘扫描.py')
sc = u.module_from_spec(_sp); _sp.loader.exec_module(sc)
_sp2 = u.spec_from_file_location('ps1', ROOT + '/99_公共/工具/31_PS1扇区校验.py')
ps1 = u.module_from_spec(_sp2); _sp2.loader.exec_module(ps1)
_sp3 = u.spec_from_file_location('f105', ROOT + '/99_公共/工具/105_统一字模全量替换.py')
f105 = u.module_from_spec(_sp3); _sp3.loader.exec_module(f105)

FONT_LEN = 0x7000
FONT_SITES = [('STDATA/OVER.PAC', 0xc000),
              ('STDATA/LABO.PAC', 0x50800)]
BLANK = 0x9f                       # 造一个全透明空白格
# 复用原版码位（字模保持不变）
SPECIAL = {'1': 0x95, '2': 0x96, '3': 0x97,
           '↑': 0xba, '？': 0xc2}
FREE = """42 43 44 5e 5f 70 71 73 74 75 76 77 78 7a 7b 7c 7d 7e
82 84 86 87 88 89 8a 8b 8c 8d 8e 91 94 98 9a 9b 9c 9d 9e 9f
a3 a4 a5 a6 a7 a9 aa ae af b0 b2 b3 b4 b5 b6 b7 b8 b9 bb bc bd be bf
c0 c1 c3 c4 c5 c6 c7 c8 c9 ca cb cd ce cf d0 d1 d2 d3 d7 d8 d9 da db dc""".split()
FREE = [int(x, 16) for x in FREE]


# ---------- 1. 记录链解析 ----------
def chains(data, lo, hi):
    """逐字符 4B 记录：[码位, 0x00, dx, dy]，dy 0xf0..0xff，dx 递增 4..24。"""
    out, o = [], lo
    while o < hi - 16:
        if data[o + 1] != 0 or not (0xf0 <= data[o + 3] <= 0xff):
            o += 1
            continue
        seq, p, prev = [], o, None
        while p + 4 <= hi:
            c, a, dx, dy = data[p:p + 4]
            if a != 0 or not (0xf0 <= dy <= 0xff):
                break
            if prev is not None and not (4 <= ((dx - prev) & 0xFF) <= 24):
                break
            seq.append((p, c))
            prev = dx
            p += 4
        if len(seq) >= 3:
            out.append(seq)
            o = p
        else:
            o += 1
    return out


def sig(ch):
    return tuple(c for _, c in ch)


def set_cell_at(buf, base, code, blob):
    """把 128B 字模写进 PAC 内 base 起始的字库 code 格（原地修改 bytearray）。"""
    assert len(blob) == 128
    band, col = divmod(code, 16)
    p = base + band * 0x800 + col * 8
    for r in range(16):
        buf[p + r * 128:p + r * 128 + 8] = blob[r * 8:r * 8 + 8]


# ---------- 2. 译文与码位分配 ----------
def load_translations():
    rows = list(csv.DictReader(open(CSV_PATH, encoding='utf-8-sig')))
    trans = {}
    for r in rows:
        i = int(r['链号'])
        t = (r['中文译文'] or '').strip()
        if t:
            trans[i] = (t, int(r['保留前N格']), int(r['原链长']),
                        (r['日文原文'] or '').strip())
    return trans


def main():
    trans = load_translations()
    files = {n: (l, z) for n, l, z in sc.list_files(SRC)}
    pacs = {n: bytearray(sc.read_at(SRC, l, z)) for n, (l, z) in files.items()
            if n in ('STDATA/OVER.PAC', 'STDATA/LABO.PAC')}
    lab, ov = pacs['STDATA/LABO.PAC'], pacs['STDATA/OVER.PAC']
    orig_lab, orig_ov = bytes(lab), bytes(ov)
    print('[src] %s' % SRC, flush=True)
    print('[pac] LABO %#x B / OVER %#x B' % (len(lab), len(ov)), flush=True)

    # 两份界面字库必须完全相同
    f_ov = bytes(ov[0xc000:0xc000 + FONT_LEN])
    f_lab = bytes(lab[0x50800:0x50800 + FONT_LEN])
    assert f_ov == f_lab, '两份界面字库不一致，停止'

    L = [c for c in chains(lab, 0xa1d0, 0xaf00) if c[0][0] >= 0xa1d0]
    O = chains(ov, 0, len(ov))
    assert len(L) == 58, 'LABO 词条链数 %d != 58' % len(L)
    print('[chain] LABO %d 条 / OVER %d 条' % (len(L), len(O)), flush=True)

    # 汉字码位分配
    chars = sorted({c for t, k, n, jp in trans.values() for c in t
                    if '一' <= c <= '鿿'})
    pool = [c for c in FREE if c != BLANK]
    assert len(pool) >= len(chars), '空闲码位不足 %d < %d' % (len(pool), len(chars))
    c2ch = dict(zip(pool[:len(chars)], chars))
    ch2c = {ch: c for c, ch in c2ch.items()}
    print('[font] %d 汉字 → 码位 %#x..%#x；空白格 %#x'
          % (len(chars), min(c2ch), max(c2ch), BLANK), flush=True)

    # 渲染字模
    cache = {}
    for c, ch in c2ch.items():
        blob = b''.join(f105.render_char(ch))
        assert len(blob) == 128
        cache[c] = blob
    blank_blob = b'\x00' * 128
    cache[BLANK] = blank_blob

    # 两份字库写入
    for name, base in FONT_SITES:
        buf = pacs[name]
        for c, blob in cache.items():
            set_cell_at(buf, base, c, blob)
        print('  [font] %s @%#x 写入 %d 格' % (name, base, len(cache)), flush=True)

    # ---------- 3. 改写记录表 ----------
    over_by_sig = defaultdict(list)
    for c in O:
        over_by_sig[sig(c)].append(c[0][0])

    def codes_of(t):
        out = []
        for ch in t:
            if '一' <= ch <= '鿿':
                out.append(ch2c[ch])
            elif ch in SPECIAL:
                out.append(SPECIAL[ch])
            else:
                raise ValueError('未映射字符 %r' % ch)
        return out

    edits = defaultdict(dict)     # (pac_name, offset) -> code
    conflicts = 0
    report = []
    for i, lc in enumerate(L, 1):
        if i not in trans:
            continue
        t, keep, n, jp = trans[i]
        assert len(lc) == n, '链%d 长度 %d != CSV %d' % (i, len(lc), n)
        new = list(sig(lc)[:keep]) + codes_of(t)
        assert keep + len(t) <= n, '链%d 译文超长' % i
        new += [BLANK] * (n - len(new))
        assert len(new) == n

        targets = [('STDATA/LABO.PAC', lc[0][0])]
        # OVER 里的同码流副本
        for off in over_by_sig.get(sig(lc), []):
            oc = next((x for x in O if x[0][0] == off), None)
            assert oc is not None and len(oc) == n
            targets.append(('STDATA/OVER.PAC', off))
        for nm, off in targets:
            for k, code in enumerate(new):
                p = off + k * 4
                if p in edits[nm] and edits[nm][p] != code:
                    conflicts += 1
                edits[nm][p] = code
        report.append((i, jp, t, keep, n, len(t), len(targets)))
    assert conflicts == 0, '码位改写冲突 %d 处' % conflicts
    print('[rec] %d 条链 → %d 个码位字节改写（冲突 %d）'
          % (len(report), sum(len(v) for v in edits.values()), conflicts), flush=True)

    # 应用：只改每 4B 记录的第 1 字节
    for nm, m in edits.items():
        buf = pacs[nm]
        for p, code in m.items():
            assert buf[p + 1] == 0 and 0xf0 <= buf[p + 3] <= 0xff, \
                '%s @%#x 不是合法记录' % (nm, p)
            buf[p] = code

    # ---------- 4. 按扇区写回 ----------
    os.makedirs(OUT_DIR, exist_ok=True)
    out_t1 = OUT_DIR + '/Rockman 8 (CN) (Track 1).bin'
    shutil.copyfile(SRC, out_t1)
    SEC, USER = 2352, 24
    patches = {}
    for name in ('STDATA/OVER.PAC', 'STDATA/LABO.PAC'):
        new, old = bytes(pacs[name]), (orig_ov if name.endswith('OVER.PAC') else orig_lab)
        assert len(new) == len(old)
        lba = files[name][0]
        for i in range(0, len(new), 2048):
            chunk, was = new[i:i + 2048], old[i:i + 2048]
            if chunk == was:
                continue
            sec, off = lba + i // 2048, i % 2048
            if sec not in patches:
                with open(SRC, 'rb') as f:
                    f.seek(sec * SEC + USER)
                    patches[sec] = bytearray(f.read(2048))
            patches[sec][off:off + len(chunk)] = chunk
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
    print('[image] 改写 %d 扇区，EDC/ECC 已重算' % len(patches), flush=True)

    # 音轨 + cue
    for i in range(2, 5):
        src = SRC_DIR + '/Rockman 8 (CN) (Track %d).bin' % i
        assert os.path.exists(src), '缺少音轨 %s' % src
        shutil.copyfile(src, OUT_DIR + '/Rockman 8 (CN) (Track %d).bin' % i)
    cue = SRC_DIR + '/Rockman 8 (CN).cue'
    assert os.path.exists(cue)
    shutil.copyfile(cue, OUT_DIR + '/Rockman 8 (CN).cue')

    # ---------- 5. 回读校验 ----------
    sc.BIN = out_t1
    nf = {n: (l, z) for n, l, z in sc.list_files(out_t1)}
    rb = {n: sc.read_at(out_t1, *nf[n])
          for n in ('STDATA/OVER.PAC', 'STDATA/LABO.PAC')}
    for name, base in FONT_SITES:
        f = rb[name][base:base + FONT_LEN]
        for c, blob in cache.items():
            assert f105.cell_bytes(f, c) == blob, \
                '%s 字格 %#x 回读不符' % (name, c)
        # 未征用格逐字节保持
        src_font = (orig_ov if name.endswith('OVER.PAC') else orig_lab)
        used = set(cache)
        for c in range(0xe0):
            if c not in used:
                assert f105.cell_bytes(f, c) == f105.cell_bytes(
                    src_font[base:base + FONT_LEN], c), '%s 非目标格 %#x 被改' % (name, c)
    # 记录表：长度 / 属性 / dx / dy 不变，仅码位变
    new_lab, new_ov = bytearray(rb['STDATA/LABO.PAC']), bytearray(rb['STDATA/OVER.PAC'])
    for name, new, old, base in (('LABO', new_lab, orig_lab, 0x50800),
                                 ('OVER', new_ov, orig_ov, 0xc000)):
        diff = [p for p in range(min(len(new), len(old))) if new[p] != old[p]]
        font_hi = base + FONT_LEN
        for p in diff:
            if base <= p < font_hi:
                continue                       # 字库区按格整体改，允许任意字节
            assert p % 4 == 0, '%s @%#x 改了记录表非码位字节' % (name, p)
        print('  [check] %s 差异 %d B，字库区外仅记录码位字节变化'
              % (name, len(diff)), flush=True)
    L2 = [c for c in chains(new_lab, 0xa1d0, 0xaf00) if c[0][0] >= 0xa1d0]
    assert len(L2) == 58, '回读链数变了！'
    for i, c in enumerate(L2, 1):
        assert len(c) == len(L[i - 1]), '链%d 长度变了' % i
        for (p, code), (p0, oldcode) in zip(c, L[i - 1]):
            assert p == p0
    print('[check] 58 条链长度/位置全通过；字格 %d 个回读全通过' % len(cache), flush=True)

    # ---------- 6. 清单 ----------
    rep = OUT_DIR + '/界面汉化清单.txt'
    with open(rep, 'w', encoding='utf-8') as f:
        f.write('《洛克人8》LOAD / SAVE 界面汉化清单（第三轮）\n')
        f.write('=' * 68 + '\n')
        f.write('译文「原汁原文」：无同义压缩、无改写、无删字。\n')
        f.write('译文短于日文的部分，多余字符位填空白格占位，记录条数不变。\n')
        f.write('字模：simsun 12px 点阵 / 纯 nib7（与正文统一字模同一渲染器）。\n')
        f.write('界面字库：OVER.PAC@0xc000 + LABO.PAC@0x50800 两份同步替换。\n')
        f.write('记录表：LABO.PAC@0xa1d0.. 与 OVER.PAC@0xc9c.. 两份同步改写。\n')
        f.write('空白格 %#x；汉字 %d 个，码位 %#x..%#x。\n\n'
                % (BLANK, len(chars), min(c2ch), max(c2ch)))
        f.write('%-4s %-32s %-24s %5s %5s %5s\n'
                % ('链', '日文原文', '中文译文', '链长', '译字', '副本'))
        f.write('-' * 68 + '\n')
        for i, jp, t, keep, n, m, nc in report:
            f.write('%-4d %-32s %-24s %5d %5d %5d%s\n'
                    % (i, jp, t, n, m, nc, '  (保留前%d格图标)' % keep if keep else ''))
        f.write('\n共 %d 条词条，%d 个码位字节改写，%d 扇区，EDC/ECC 已重算。\n'
                % (len(report), sum(len(v) for v in edits.values()), len(patches)))
        f.write('\n注意：OPTION 设置页菜单文字为烘焙贴图，不在本轮记录表内。\n')
    print('[done] 清单 → %s' % rep, flush=True)
    print('[done] 候选镜像 → %s' % out_t1, flush=True)


if __name__ == '__main__':
    main()
