#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""109_界面叠字修正.py —— 第三轮 r3.3：修掉问句末尾叠字（选项排布恢复原样）。

★ 用户实机反馈（2026-11-11 10:07 / 10:08 两张截图）
  1) 键位图标、白框「收集的螺丝 □2」已恢复（r2 生效）；
  2) 「要读取哪个数据？」句末仍是糊字，放大看是「据」和「取」叠在一起；
  3) 选记忆卡页两个选项首字没对齐。

★ 2026-11-11 11:47 用户第三次实机反馈（本版 r3.3 的唯一改动）
  · 图 2「要读取哪个数据？」已完全正常 → 叠字修正 + 手工问号保留。
  · 图 1 选记忆卡页：r3.2 给链 2/3/7/8 加的「前导空白格」仍未做到
    首字对齐，用户明确表示「调整困难就不用对齐了，恢复原样吧」。
  · 因此本版把 LEAD_BLANK 置空：链 2/3/7/8 的码位序列回到 r2 原样
    （首格即译文首字，链尾补空白），dx / attr / dy 本来就从未改动。
  · 图标区、53 条译文、字模、问号、链25 重复层、OVER 固定偏移同步
    全部保持 r3.2 定案不动。

★ 根因（决定性证据）
  LABO.PAC 记录表里，链25「ロード」三格的 (dx,dy,码位) =
  链24「どのデータをロードしますか？」第 7~9 格，完全相同：
      链24[7..9] = 6f@248, de@5, 80@17
      链25[1..3] = 6f@248, de@5, 80@17
  这是同一批字的「重复绘制层」（原版叠画同一个字，看不出来）。
  107/108 号把链25 当成独立词条译成了「读取」，于是同一坐标
  画上了「据 / ？」（链24）和「读 / 取」（链25）→ 叠字。
  全量扫描 58 条链，只有这一组是「整条链完整复刻另一链的连续片段」；
  其余 6 组（记忆卡1/2、数据1/2/3 等）是并列选项，不叠加。

★ r3 修正（译文一字未改）
  · 链25 不再独立翻译，码位跟随链24 第 7~9 格 → 叠画同一个字。
  · r3.2 曾给链 2/3/7/8 加前导空白格试图让中文选项首字对齐，
    用户 11:47 实机确认仍未对齐并要求恢复原样 → r3.3 已取消。
  · 界面字库、图标区、空白格、53 条译文全部沿用 r2 定案。

用法: python 99_公共/工具/109_界面叠字修正.py [源Track1] [输出目录]
默认源: 03_洛克人8/成品_排版修正版/Rockman 8 (CN) (Track 1).bin
默认输出: 03_洛克人8/成品_界面汉化版/   （覆盖，硬链接入口同步）
"""
import importlib.util as u
import os
import shutil
import sys
from collections import defaultdict

ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
os.chdir(ROOT)
_sp = u.spec_from_file_location('m108', ROOT + '/99_公共/工具/108_界面汉化修正版.py')
m = u.module_from_spec(_sp); _sp.loader.exec_module(m)
t, f105, sc, ps1 = m.t, m.f105, m.sc, m.ps1

SRC = (sys.argv[1] if len(sys.argv) > 1 else
       ROOT + '/03_洛克人8/成品_排版修正版/Rockman 8 (CN) (Track 1).bin')
OUT_DIR = (sys.argv[2] if len(sys.argv) > 2 else
           ROOT + '/03_洛克人8/成品_界面汉化版')
SRC_DIR = os.path.dirname(SRC)
FONT_LEN, FONT_SITES = t.FONT_LEN, t.FONT_SITES
BLANK, ICON_LO = m.BLANK, m.ICON_LO
POOL_LO, POOL_HI, MIN_INK = m.POOL_LO, m.POOL_HI, m.MIN_INK
SPECIAL_KEEP = m.SPECIAL_KEEP

# ★ r3.3（2026-11-11 11:47 用户指令）：选项对齐尝试放弃，恢复 r2 原样。
#   保留空集结构以便追溯；切勿再填回 {2,3,7,8}——实机证明前移一格仍
#   对不齐，且会把译文首字推到原版第 2 格 dx，比原样更偏。
#   链尾空白补齐由下面 plan 的 [BLANK] * (n-len(new)) 处理，不受影响。
LEAD_BLANK = set()

# ★ 手工 12x12 点阵全角问号：simsun.ttc 12px 的 U+FF1F 在本渲染器下
#   会得到「两条竖列」的畸形字（render_char('？') 实测），原版 0xc2 又是
#   多级灰圆体、与纯 nib7 中文混排不协调。故直接给一个清晰的纯 nib7「？」。
Q_PATTERN = [
    '...######...',
    '..##....##..',
    '..##....##..',
    '........##..',
    '.......##...',
    '......##....',
    '......##....',
    '............',
    '......##....',
    '......##....',
    '............',
    '............',
]


def question_blob():
    cell = [[0] * 16 for _ in range(16)]
    for r, line in enumerate(Q_PATTERN):
        assert len(line) == 12
        for x, ch in enumerate(line):
            if ch == '#':
                cell[4 + r][2 + x] = 7
    rows = []
    for y in range(16):
        b = bytearray(8)
        for x in range(16):
            if not cell[y][x]:
                continue
            if x % 2 == 0:
                b[x // 2] |= 7
            else:
                b[x // 2] |= 7 << 4
        rows.append(bytes(b))
    return b''.join(rows)


def load_pacs(binpath):
    fs = {n: (l, z) for n, l, z in sc.list_files(binpath)}
    names = ('STDATA/OVER.PAC', 'STDATA/LABO.PAC')
    return fs, {n: bytearray(sc.read_at(binpath, *fs[n])) for n in names}


def rec_of(data, p, k):
    c, a, dx, dy = data[p + k * 4:p + k * 4 + 4]
    return (dx, dy, c)


def main():
    trans = t.load_translations()
    fs, pacs = load_pacs(SRC)
    lab, ov = pacs['STDATA/LABO.PAC'], pacs['STDATA/OVER.PAC']
    orig_lab, orig_ov = bytes(lab), bytes(ov)
    print('[src] %s' % SRC, flush=True)

    FONT_O = bytes(ov[0xc000:0xc000 + FONT_LEN])
    assert FONT_O == bytes(lab[0x50800:0x50800 + FONT_LEN]), '两份界面字库不一致'
    L = [c for c in t.chains(lab, 0xa1d0, 0xaf00) if c[0][0] >= 0xa1d0]
    O = t.chains(ov, 0, len(ov))
    assert len(L) == 58, 'LABO 链数 %d != 58' % len(L)
    print('[chain] LABO %d 条 / OVER %d 条' % (len(L), len(O)), flush=True)

    # ---- 1. 保留码位 + 低区安全池（与 r2 完全一致） ----
    reserved = set()
    for i, ch in enumerate(L, 1):
        keep = trans[i][1] if i in trans else len(ch)
        for j, (p, code) in enumerate(ch):
            if j < keep or i not in trans:
                reserved.add(code)
    reserved |= set(SPECIAL_KEEP.values())

    def ink(c):
        return sum(1 for x in f105.cell_bytes(FONT_O, c) if x)

    pool = [c for c in range(POOL_LO, POOL_HI)
            if c not in reserved and c != BLANK and ink(c) >= MIN_INK]
    chars = sorted({ch for x, k, n, j in trans.values() for ch in x
                    if '一' <= ch <= '鿿'})
    need = chars + ['？']
    assert len(pool) >= len(need), '低区安全池不足'
    ch2c = {ch: c for ch, c in zip(need, pool)}
    c2ch = {c: ch for ch, c in ch2c.items()}
    print('[font] %d 汉字 + 中文问号 → 码位 %#x..%#x；空白 %#x；图标区 >=%#x 不动'
          % (len(chars), min(ch2c.values()), max(ch2c.values()), BLANK, ICON_LO), flush=True)

    # ---- 2. 写字库 ----
    cache = {c: b''.join(f105.render_char(ch)) for c, ch in c2ch.items()}
    q = question_blob()
    assert len(q) == 128
    cache[ch2c['？']] = q          # 覆盖畸形字体问号
    for c, b in cache.items():
        assert len(b) == 128
    cache[BLANK] = b'\x00' * 128
    print('[font] 问号改用手工 12x12 点阵（纯 nib7）', flush=True)
    for name, base in FONT_SITES:
        for c, blob in cache.items():
            t.set_cell_at(pacs[name], base, c, blob)
    print('[font] 两份字库各写入 %d 格' % len(cache), flush=True)

    # ---- 3. 生成每条链的码位计划 ----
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

    plan = {}
    for i, lc in enumerate(L, 1):
        if i not in trans:
            plan[i] = list(t.sig(lc))
            continue
        s, keep, n, jp = trans[i]
        assert len(lc) == n, '链%d 长度不符' % i
        new = list(t.sig(lc)[:keep]) + codes_of(s)
        assert keep + len(s) <= n, '链%d 译文超长' % i
        new += [BLANK] * (n - len(new))
        plan[i] = new
    for i in LEAD_BLANK:
        assert plan[i][-1] == BLANK, '链%d 尾部非空白，不能安全前移' % i
        plan[i] = [BLANK] + plan[i][:-1]
    print('[align] r3.3：选项排布恢复 r2 原样，链 2/3/7/8 不加前导空白格；'
          '译文首字落在原版首格 dx，链尾补空白（LEAD_BLANK=%s）'
          % sorted(LEAD_BLANK), flush=True)

    # ---- 4. 重复绘制层消解 ----
    # 全量扫描「整条链 = 另一链的连续片段」的候选；但只有链24/25 这一组
    # 经实机证实是同页同时渲染的叠画层。其余候选是不同页面的并列词条
    # （如链5/6 与链48/49，链47/51），原版 dx 恰好相同，跟随会改坏译文。
    DUP_FIX = {25: (24, 6)}              # 链25 → 链24 第 7 格起（0-based 6）
    candidates = []
    for j, b in enumerate(L, 1):
        nb = len(b)
        for i, a in enumerate(L, 1):
            if i == j or nb > len(a):
                continue
            for k in range(len(a) - nb + 1):
                if all(rec_of(orig_lab, a[0][0], k + z) ==
                       rec_of(orig_lab, b[0][0], z) for z in range(nb)):
                    same = sum(1 for z in range(nb)
                               if plan[j][z] == plan[i][k + z])
                    candidates.append((j, i, k + 1, nb, same))
                    break
            if candidates and candidates[-1][0] == j:
                break
    dup_report = []
    for j, (i, k) in DUP_FIX.items():
        nb = len(L[j - 1])
        assert k + nb <= len(L[i - 1]), '重复层片段越界'
        assert all(rec_of(orig_lab, L[i - 1][0][0], k + z) ==
                   rec_of(orig_lab, L[j - 1][0][0], z) for z in range(nb)), \
            '链%d/链%d 不是同坐标同码的重复层' % (j, i)
        for z in range(nb):
            plan[j][z] = plan[i][k + z]
        dup_report.append((j, i, k + 1, nb, nb))
        print('[dup] 链%-2d 跟随链%-2d 第 %d..%d 格（重复绘制层，叠画同一字）'
              % (j, i, k + 1, k + nb), flush=True)
    others = [x for x in candidates if x[0] not in DUP_FIX]
    print('[dup] 全量候选 %d 组；其余 %d 组为不同页面并列词条，保持独立译文：%s'
          % (len(candidates), len(others),
             ', '.join('链%d⊂链%d' % (x[0], x[1]) for x in others)), flush=True)

    # ---- 5. 写记录表（LABO 按偏移，OVER 按固定偏移副本同步） ----
    # ★ 不用 sig 匹配：链2/7、3/8、25/52、46/50、47/51 的码位序列完全相同，
    #   sig 匹配会把它们混到同一 OVER 位置（r2 因译文相同未暴露，r3 会冲突）。
    #   实测两份记录表是顺序副本，LABO 偏移 - 0x9534 = OVER 偏移，逐格相同。
    OVER_DELTA = 0x9534
    over_offsets = {}
    for i, lc in enumerate(L, 1):
        p, q, n = lc[0][0], lc[0][0] - OVER_DELTA, len(plan[i])
        if (q >= 0 and q + 4 * n <= len(orig_ov) and
                all(orig_ov[q + k * 4] == orig_lab[p + k * 4] for k in range(n))):
            over_offsets[i] = q
    print('[rec] OVER 固定偏移副本 %d/%d 条（其余链在 OVER 中无副本）'
          % (len(over_offsets), len(L)), flush=True)
    edits = defaultdict(dict)
    for i, lc in enumerate(L, 1):
        targets = [('STDATA/LABO.PAC', lc[0][0])]
        if i in over_offsets:
            targets.append(('STDATA/OVER.PAC', over_offsets[i]))
        for nm, off in targets:
            for k, code in enumerate(plan[i]):
                p = off + k * 4
                if p in edits[nm] and edits[nm][p] != code:
                    raise AssertionError('码位改写冲突 %s @%#x 链%d 第%d格 旧=%02x 新=%02x'
                                         % (nm, p, i, k + 1, edits[nm][p], code))
                edits[nm][p] = code
    print('[rec] %d 条链 / OVER 副本 %d 条 / %d 个码位字节'
          % (len(L), len(over_offsets), sum(len(v) for v in edits.values())), flush=True)
    for nm, m2 in edits.items():
        buf = pacs[nm]
        for p, code in m2.items():
            assert buf[p + 1] == 0 and 0xf0 <= buf[p + 3] <= 0xff, \
                '%s @%#x 非法记录' % (nm, p)
            buf[p] = code

    # ---- 6. 写盘 + EDC/ECC ----
    os.makedirs(OUT_DIR, exist_ok=True)
    out_t1 = OUT_DIR + '/Rockman 8 (CN) (Track 1).bin'
    shutil.copyfile(SRC, out_t1)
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
        shutil.copyfile(SRC_DIR + '/Rockman 8 (CN) (Track %d).bin' % i,
                        OUT_DIR + '/Rockman 8 (CN) (Track %d).bin' % i)
    shutil.copyfile(SRC_DIR + '/Rockman 8 (CN).cue', OUT_DIR + '/Rockman 8 (CN).cue')

    # ---- 7. 回读校验 ----
    nf = {n: (l, z) for n, l, z in sc.list_files(out_t1)}
    rb = {n: sc.read_at(out_t1, *nf[n])
          for n in ('STDATA/OVER.PAC', 'STDATA/LABO.PAC')}
    for name, base in FONT_SITES:
        f_new = rb[name][base:base + FONT_LEN]
        f_old = (orig_ov if name.endswith('OVER.PAC') else orig_lab)[base:base + FONT_LEN]
        for c, blob in cache.items():
            assert f105.cell_bytes(f_new, c) == blob, '%s 字格 %#x 回读不符' % (name, c)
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
            assert p % 4 == 0, '%s @%#x 改了非码位字节' % (name, p)
    L2 = [c for c in t.chains(new_lab, 0xa1d0, 0xaf00) if c[0][0] >= 0xa1d0]
    assert len(L2) == 58
    for i, lc in enumerate(L2, 1):
        assert len(lc) == len(L[i - 1]) and lc[0][0] == L[i - 1][0][0]
        assert list(t.sig(lc)) == plan[i], '链%d 回读译文不符' % i
        if i in over_offsets:
            off = over_offsets[i]
            got = [new_ov[off + k * 4] for k in range(len(plan[i]))]
            assert got == plan[i], 'OVER 副本 @%#x 回读不符' % off
    # 重复层一致性复核
    for j, i, k, nb, same in dup_report:
        for z in range(nb):
            assert new_lab[L[j - 1][0][0] + z * 4] == \
                   new_lab[L[i - 1][0][0] + (k - 1 + z) * 4], '重复层仍不一致'
    print('[check] 58 条链 + OVER 副本逐字通过；图标区 %d 格未动；重复层 %d 组一致'
          % (0xe0 - ICON_LO, len(dup_report)), flush=True)

    # ---- 8. 清单 ----
    rep = OUT_DIR + '/界面汉化清单.txt'
    with open(rep, 'w', encoding='utf-8') as f:
        f.write('《洛克人8》LOAD / SAVE 界面汉化清单（第三轮 r3.3 定稿版）\n')
        f.write('=' * 72 + '\n')
        f.write('r1：53 条词条汉化（107 号）。\n')
        f.write('r2：图标区 0x94..0xdf 逐字节复原，汉字+中文问号移到 0x20..0x93（108 号）。\n')
        f.write('r3：链25 是链24 第 7~9 格的「重复绘制层」，原版两处码位完全相同、\n')
        f.write('    叠画看不出来；r1/r2 把链25 当独立词条译成「读取」，同一坐标\n')
        f.write('    写上「据/？」与「读/取」→ 句末糊字。本版让链25 跟随链24。\n')
        f.write('    问号另改用手工 12x12 点阵（原字模全角问号是畸形双竖列）。\n')
        f.write('    r3.2 曾给链 2/3/7/8 加前导空白格试图让选项首字对齐；\n')
        f.write('    用户 2026-11-11 11:47 实机确认仍未对齐，要求「恢复原样」。\n')
        f.write('    r3.3 已取消该前移：链 2/3/7/8 回到 r2 原样，\n')
        f.write('    译文首字落在原版首格 dx，链尾补空白；dx/attr/dy 从未改动。\n')
        f.write('译文「原汁原文」：无同义压缩、无改写、无删字；记录条数 / attr /\n')
        f.write('dx / dy 逐字节不变；仅改码位字节与界面字库字模。\n')
        f.write('字模：simsun 12px 点阵 / 纯 nib7；空白格 %#x；图标区 >=%#x 全不动。\n\n'
                % (BLANK, ICON_LO))
        f.write('%-4s %-34s %-26s %5s %5s %5s\n'
                % ('链', '日文原文', '中文译文', '链长', '译字', '副本'))
        f.write('-' * 72 + '\n')
        for i, lc in enumerate(L, 1):
            if i not in trans:
                continue
            s, keep, n, jp = trans[i]
            tag = ''
            if i == 25:
                tag = '  (链24 重复绘制层，跟随主链，不独立显示)'
            elif i in LEAD_BLANK:
                tag = '  (前移 1 空白格对齐)'
            elif keep:
                tag = '  (保留前%d格原版图标)' % keep
            f.write('%-4d %-34s %-26s %5d %5d %5d%s\n'
                    % (i, jp, s, n, len(s),
                       1 if i in over_offsets else 0, tag))
        f.write('\n重复绘制层：%s\n' %
                '、'.join('链%d→链%d[%d..%d]' % (j, i, k, k + nb - 1)
                         for j, i, k, nb, s in dup_report))
        f.write('共 %d 个码位字节改写，%d 扇区，EDC/ECC 已重算。\n'
                % (sum(len(v) for v in edits.values()), len(patches)))
        f.write('\n注意：OPTION 设置页菜单文字为烘焙贴图，不在本轮记录表内。\n')
    print('[done] 清单 → %s' % rep, flush=True)
    print('[done] 镜像 → %s' % out_t1, flush=True)


if __name__ == '__main__':
    main()
