#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""108_界面汉化修正版.py —— 第三轮 r2：修正图标被覆盖 + 问号显示异常。

★ 用户实机反馈（2026-11-11 09:17 / 09:19 两张截图）
  1) 读档页底部键位提示处出现蓝字「行」「记」，原版应为 ○ / × 按钮图标；
  2) 白框内「收集的螺丝  备2」，「备」原版应为数量图标；
  3) 「要读取哪个数据？」句末出现糊成一团的字（用户描述为乱码）。

★ 根因
  107 号把 79 个汉字分配到了「记录表未使用」的 84 个码位，但其中
  0xc5 / 0xc7 / 0x94 / 0x9f 等属于界面的「图标/符号区」（>=0x94），
  由运行时硬编码引用，不在 58 条词条链里 → 字模被重绘后图标位置显示汉字。
  另外译文里的「？」沿用原版 0xc2 多级灰抗锯齿字模，与纯 nib7 中文点阵
  混排时笔画糊在一起。

★ r2 修正方案（严格不碰译文）
  · 界面字库 0x94..0xdf 的「图标/数字/箭头/符号区」逐字节保持原版；
    键位图标、数量图标、1/2/3、↑ 等全部原样恢复。
  · 79 个汉字 + 1 个自渲染中文问号，全部改放到 0x20..0x93 的
    「日文假名/汉字区」中不再被引用的格（避开稀疏符号格与保留码位）。
  · 空白占位格改到低区稀疏格 0x58，0x9f 恢复原字模。
  · 记录表仍只改「码位」第 1 字节，条数 / attr / dx / dy 逐字节不变；
    译文一字未改，短于日文的链尾填空白格占位。

用法: python 99_公共/工具/108_界面汉化修正版.py [源Track1] [输出目录]
默认源: 03_洛克人8/成品_排版修正版/Rockman 8 (CN) (Track 1).bin
默认输出: 03_洛克人8/成品_界面汉化版/   （覆盖 r1，硬链接入口同步）
"""
import importlib.util as u
import os
import shutil
import sys
from collections import defaultdict

ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
os.chdir(ROOT)
_sp = u.spec_from_file_location('t107', ROOT + '/99_公共/工具/107_界面LOAD与SAVE汉化.py')
t = u.module_from_spec(_sp); _sp.loader.exec_module(t)
sc, ps1, f105 = t.sc, t.ps1, t.f105

SRC = (sys.argv[1] if len(sys.argv) > 1 else
       ROOT + '/03_洛克人8/成品_排版修正版/Rockman 8 (CN) (Track 1).bin')
OUT_DIR = (sys.argv[2] if len(sys.argv) > 2 else
           ROOT + '/03_洛克人8/成品_界面汉化版')
SRC_DIR = os.path.dirname(SRC)
FONT_LEN = t.FONT_LEN
FONT_SITES = t.FONT_SITES

ICON_LO = 0x94            # 图标区起点：>= 此值的字模一律不动
POOL_LO, POOL_HI = 0x20, 0x94
MIN_INK = 26              # 原字模非零字节数下限，排除稀疏符号格
BLANK = 0x58              # 低区稀疏格，清零作空白占位（0x9f 恢复原状）
# 沿用原版码位（字模保持原版）
SPECIAL_KEEP = {'1': 0x95, '2': 0x96, '3': 0x97, '↑': 0xba}


def load_pacs(binpath):
    fs = {n: (l, z) for n, l, z in sc.list_files(binpath)}
    names = ('STDATA/OVER.PAC', 'STDATA/LABO.PAC')
    return fs, {n: bytearray(sc.read_at(binpath, *fs[n])) for n in names}


def short_ref_codes(lab, ov, covered):
    """保守收集链外「4B 连续记录」里出现的码位（LABO / OVER 两处都出现才采信）。"""
    def one(data, lo, hi):
        s, p = set(), lo
        while p < hi - 8:
            if p in covered:
                p += 4
                continue
            c, a, dx, dy = data[p:p + 4]
            c2, a2, dx2, dy2 = data[p + 4:p + 8]
            if (a == 0 and 0xf0 <= dy <= 0xff and a2 == 0 and
                    0xf0 <= dy2 <= 0xff and 4 <= ((dx2 - dx) & 255) <= 24):
                s.add(c); s.add(c2)
            p += 4
        return s
    return one(lab, 0x9f00, 0xb000) & one(ov, 0x0, 0x3000)


def main():
    trans = t.load_translations()
    fs, pacs = load_pacs(SRC)
    lab, ov = pacs['STDATA/LABO.PAC'], pacs['STDATA/OVER.PAC']
    orig_lab, orig_ov = bytes(lab), bytes(ov)
    print('[src] %s' % SRC, flush=True)

    f_ov = bytes(ov[0xc000:0xc000 + FONT_LEN])
    f_lab = bytes(lab[0x50800:0x50800 + FONT_LEN])
    assert f_ov == f_lab, '两份界面字库不一致，停止'
    FONT_O = f_ov                         # 原版界面字库（r2 源仍是日文）

    L = [c for c in t.chains(lab, 0xa1d0, 0xaf00) if c[0][0] >= 0xa1d0]
    O = t.chains(ov, 0, len(ov))
    assert len(L) == 58, 'LABO 词条链数 %d != 58' % len(L)
    print('[chain] LABO %d 条 / OVER %d 条' % (len(L), len(O)), flush=True)

    # ---- 1. 保留码位（改写后仍会被引用的原版码位） ----
    covered, reserved = set(), set()
    for i, ch in enumerate(L, 1):
        keep = trans[i][1] if i in trans else len(ch)
        for j, (p, code) in enumerate(ch):
            covered.add(p)
            if j < keep or i not in trans:
                reserved.add(code)
    reserved |= set(SPECIAL_KEEP.values())
    extra = short_ref_codes(orig_lab, orig_ov, covered)
    print('[reuse] 保留码位 %d 个 / 链外短记录共有码位 %d 个'
          % (len(reserved), len(extra)), flush=True)

    # ---- 2. 低区安全池 ----
    def ink(c):
        return sum(1 for x in f105.cell_bytes(FONT_O, c) if x)
    # 说明：链外短记录扫描（extra）经实机反证并不可靠 —— 被破坏的图标码位
    # 0xc5/0xc7/0x94 都不在其中，它们由运行时硬编码引用、不在盘上记录表里。
    # 因此真正的保护边界是「>=0x94 图标区一律不动」，extra 只作报告用。
    pool = [c for c in range(POOL_LO, POOL_HI)
            if c not in reserved and c != BLANK and ink(c) >= MIN_INK]
    chars = sorted({ch for x, k, n, j in trans.values() for ch in x
                    if '一' <= ch <= '鿿'})
    need = chars + ['？']                 # 自渲染中文全角问号
    assert len(pool) >= len(need), '低区安全池不足 %d < %d' % (len(pool), len(need))
    ch2c = {ch: c for ch, c in zip(need, pool)}
    c2ch = {c: ch for ch, c in ch2c.items()}
    assert max(ch2c.values()) < ICON_LO, '汉字码位侵入图标区'
    print('[font] %d 汉字 + 中文问号 → 低区码位 %#x..%#x；空白格 %#x；图标区 >=%#x 全不动'
          % (len(chars), min(ch2c.values()), max(ch2c.values()), BLANK, ICON_LO), flush=True)

    # ---- 3. 渲染 & 写入两份字库 ----
    cache = {c: b''.join(f105.render_char(ch)) for c, ch in c2ch.items()}
    for c, b in cache.items():
        assert len(b) == 128
    cache[BLANK] = b'\x00' * 128
    for name, base in FONT_SITES:
        for c, blob in cache.items():
            t.set_cell_at(pacs[name], base, c, blob)
        print('  [font] %s @%#x 写入 %d 格（全部 < %#x）'
              % (name, base, len(cache), ICON_LO), flush=True)

    # ---- 4. 改写记录表 ----
    over_by_sig = defaultdict(list)
    for c in O:
        over_by_sig[t.sig(c)].append(c[0][0])

    def codes_of(s):
        out = []
        for ch in s:
            if ch in ch2c:
                out.append(ch2c[ch])
            elif ch in SPECIAL_KEEP:
                out.append(SPECIAL_KEEP[ch])
            else:
                raise ValueError('未映射字符 %r' % ch)
        return out

    edits = defaultdict(dict)
    report, conflicts = [], 0
    for i, lc in enumerate(L, 1):
        if i not in trans:
            continue
        s, keep, n, jp = trans[i]
        assert len(lc) == n, '链%d 长度 %d != CSV %d' % (i, len(lc), n)
        new = list(t.sig(lc)[:keep]) + codes_of(s)
        assert keep + len(s) <= n, '链%d 译文超长' % i
        new += [BLANK] * (n - len(new))
        assert len(new) == n
        targets = [('STDATA/LABO.PAC', lc[0][0])]
        for off in over_by_sig.get(t.sig(lc), []):
            oc = next((x for x in O if x[0][0] == off), None)
            assert oc is not None and len(oc) == n
            targets.append(('STDATA/OVER.PAC', off))
        for nm, off in targets:
            for k, code in enumerate(new):
                p = off + k * 4
                if p in edits[nm] and edits[nm][p] != code:
                    conflicts += 1
                edits[nm][p] = code
        report.append((i, jp, s, keep, n, len(s), len(targets)))
    assert conflicts == 0, '码位改写冲突 %d 处' % conflicts
    print('[rec] %d 条链 → %d 个码位字节改写（冲突 %d）'
          % (len(report), sum(len(v) for v in edits.values()), conflicts), flush=True)
    for nm, m in edits.items():
        buf = pacs[nm]
        for p, code in m.items():
            assert buf[p + 1] == 0 and 0xf0 <= buf[p + 3] <= 0xff, \
                '%s @%#x 不是合法记录' % (nm, p)
            buf[p] = code

    # ---- 5. 写回扇区 ----
    os.makedirs(OUT_DIR, exist_ok=True)
    out_t1 = OUT_DIR + '/Rockman 8 (CN) (Track 1).bin'
    shutil.copyfile(SRC, out_t1)          # 截断写入，保留 inode → 硬链接入口同步
    SEC, USER = 2352, 24
    patches = {}
    for name in ('STDATA/OVER.PAC', 'STDATA/LABO.PAC'):
        new = bytes(pacs[name])
        old = orig_ov if name.endswith('OVER.PAC') else orig_lab
        assert len(new) == len(old)
        lba = fs[name][0]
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

    for i in range(2, 5):
        src = SRC_DIR + '/Rockman 8 (CN) (Track %d).bin' % i
        shutil.copyfile(src, OUT_DIR + '/Rockman 8 (CN) (Track %d).bin' % i)
    shutil.copyfile(SRC_DIR + '/Rockman 8 (CN).cue', OUT_DIR + '/Rockman 8 (CN).cue')

    # ---- 6. 回读校验 ----
    nf = {n: (l, z) for n, l, z in sc.list_files(out_t1)}
    rb = {n: sc.read_at(out_t1, *nf[n])
          for n in ('STDATA/OVER.PAC', 'STDATA/LABO.PAC')}
    for name, base in FONT_SITES:
        f_new = rb[name][base:base + FONT_LEN]
        f_old = (orig_ov if name.endswith('OVER.PAC') else orig_lab)[base:base + FONT_LEN]
        for c, blob in cache.items():
            assert f105.cell_bytes(f_new, c) == blob, '%s 字格 %#x 回读不符' % (name, c)
        for c in range(0xe0):
            if c in cache:
                continue
            assert f105.cell_bytes(f_new, c) == f105.cell_bytes(f_old, c), \
                '%s 非目标格 %#x 被改' % (name, c)
        for c in range(ICON_LO, 0xe0):
            assert f105.cell_bytes(f_new, c) == f105.cell_bytes(f_old, c), \
                '%s 图标区 %#x 被改' % (name, c)
    new_lab, new_ov = bytearray(rb['STDATA/LABO.PAC']), bytearray(rb['STDATA/OVER.PAC'])
    for name, new, old, base in (('LABO', new_lab, orig_lab, 0x50800),
                                 ('OVER', new_ov, orig_ov, 0xc000)):
        diff = [p for p in range(min(len(new), len(old))) if new[p] != old[p]]
        for p in diff:
            if base <= p < base + FONT_LEN:
                continue
            assert p % 4 == 0, '%s @%#x 改了记录表非码位字节' % (name, p)
        print('  [check] %s 差异 %d B，字库区外仅记录码位字节变化'
              % (name, len(diff)), flush=True)
    L2 = [c for c in t.chains(new_lab, 0xa1d0, 0xaf00) if c[0][0] >= 0xa1d0]
    assert len(L2) == 58
    for i, c in enumerate(L2, 1):
        assert len(c) == len(L[i - 1]) and c[0][0] == L[i - 1][0][0]
    # 每条译文逐字回读
    for i, lc in enumerate(L2, 1):
        if i not in trans:
            continue
        s, keep, n, jp = trans[i]
        want = [x for _, x in lc[:keep]] + codes_of(s) + [BLANK] * (n - keep - len(s))
        assert [x for _, x in lc] == want, '链%d 回读译文不符' % i
    print('[check] 58 条链长度/位置/译文逐字全通过；%d 个字格回读全通过；'
          '图标区 %d 格逐字节保持原版' % (len(cache), 0xe0 - ICON_LO), flush=True)

    # ---- 7. 清单 ----
    rep = OUT_DIR + '/界面汉化清单.txt'
    with open(rep, 'w', encoding='utf-8') as f:
        f.write('《洛克人8》LOAD / SAVE 界面汉化清单（第三轮 r2 修正版）\n')
        f.write('=' * 72 + '\n')
        f.write('r2 修正：107 号把汉字放进了 >=0x94 的图标区，覆盖了键位 ○/×、\n')
        f.write('数量符号等原版图标。本版把全部汉字 + 中文问号移到 0x20..0x93\n')
        f.write('的假名/汉字区，图标区 0x94..0xdf 逐字节保持原版。\n')
        f.write('译文「原汁原文」：无同义压缩、无改写、无删字；短于日文的链尾\n')
        f.write('填空白格占位，记录条数 / attr / dx / dy 逐字节不变。\n')
        f.write('字模：simsun 12px 点阵 / 纯 nib7（与正文统一字模同一渲染器）。\n')
        f.write('空白格 %#x；汉字 %d 个 + 中文问号 1 个 → 码位 %#x..%#x。\n\n'
                % (BLANK, len(chars), min(ch2c.values()), max(ch2c.values())))
        f.write('%-4s %-34s %-26s %5s %5s %5s\n'
                % ('链', '日文原文', '中文译文', '链长', '译字', '副本'))
        f.write('-' * 72 + '\n')
        for i, jp, s, keep, n, m, nc in report:
            f.write('%-4d %-34s %-26s %5d %5d %5d%s\n'
                    % (i, jp, s, n, m, nc, '  (保留前%d格图标)' % keep if keep else ''))
        f.write('\n共 %d 条词条，%d 个码位字节改写，%d 扇区，EDC/ECC 已重算。\n'
                % (len(report), sum(len(v) for v in edits.values()), len(patches)))
        f.write('\n注意：OPTION 设置页菜单文字为烘焙贴图，不在本轮记录表内。\n')
    print('[done] 清单 → %s' % rep, flush=True)
    print('[done] 修正版镜像 → %s' % out_t1, flush=True)


if __name__ == '__main__':
    main()
