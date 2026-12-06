#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""104_完全汉化版3_合成.py —— 在原汁原文版1 基础上，汉化全部蓝框文本。

★ 相比 v2 的三处决定性修正
  1) 发现「部件名称记录表」在 LABO.PAC @0xBBF0..0xBE24，共 17 条，
     v2 完全没改，部件说明页顶部的日文部件名仍被汉字字模顶替。
     译文直接取用户原始 CSV「部件名」列（原汁原文，零改动），
     这 40 个汉字全在 mapB 现成字库里，不需要新增字模。
  2) 记录表不是「一字符串」，dx 回退才是新串起点。
     v2 把 0xBEB0「いいえ / やめる」和 0xBEC8「4コ / 5コ」当成整串平铺，
     导致部件列表只剩一个孤零零的「消」、数字互相重叠。v3 按真实分段写。
  3) 0xBEB0 拆成「不要」/「取消」两段，各自保留原 attr/dx/dy。

★ 记录格式（GDB 动态取证）
  每字符 4B = [码位+0x20, 属性, x偏移, y偏移]；运行时映射到 RAM 0x8007E1F0..
  绘制用 POLY_FT4(0x2C)，不是 SPRT。LOC: STDATA/LABO.PAC。

★ 零扩容：只补 13 个菜单专用新汉字字模；只改 LABO.PAC 的 3 个扇区。
"""
import importlib.util as u
import json
import os
import shutil

ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
os.chdir(ROOT)

V1_DIR = ROOT + '/03_洛克人8/成品_原汁原文版1'
OUT_DIR = os.environ.get('MM8_OUT', ROOT + '/03_洛克人8/成品_完全汉化版3')
V1 = V1_DIR + '/Rockman 8 (CN) (Track 1).bin'

_sp = u.spec_from_file_location('t41', ROOT + '/99_公共/工具/41_试验版0号_合成.py')
t = u.module_from_spec(_sp)
_sp.loader.exec_module(t)
sc = t.sc
sc.BIN = V1
_sp2 = u.spec_from_file_location('ps1', ROOT + '/99_公共/工具/31_PS1扇区校验.py')
ps1 = u.module_from_spec(_sp2)
_sp2.loader.exec_module(ps1)

# ---------- 码表 ----------
mapB = json.load(open(ROOT + '/03_洛克人8/_dbg/mm8/hack_chartable_B.json',
                      encoding='utf-8'))['ch2cell']
ch2cell = {ch: (int(v, 0) if isinstance(v, str) else v) for ch, v in mapB.items()}
BLANK = 0x9F             # 全零格
FREE = [0x95, 0x96, 0x9C, 0x9D, 0xA2, 0xA3, 0xA4, 0xA5, 0xA6, 0xA7,
        0xA8, 0xA9, 0xAA, 0xAB, 0xAC, 0xB1, 0xB3, 0xB4, 0xB5, 0xB6]
NEW_CHARS = '请制作存档选项模式研究所是'
assert len(set(NEW_CHARS)) == 13
extra = {}
for ch, cell in zip(dict.fromkeys(NEW_CHARS), FREE):
    assert cell not in ch2cell.values(), '格 %#x 已占用' % cell
    extra[ch] = cell
    ch2cell[ch] = cell
print('[font] 新增 %d 字 → %s' % (
    len(extra), ' '.join('%s=%#x' % (c, extra[c]) for c in extra)), flush=True)

DIGIT = {'4': 0x98, '5': 0x99, '6': 0x9A, '7': 0x9B}

# ---------- 17 条部件名（译文逐字取自 翻译/STAGE00_剧情与部件_译文.csv「部件名」） ----------
PARTS = [
    (0xBBF0, 8,  '节能装置'),      # エナジーセイバー
    (0xBC10, 7,  '力量护盾'),      # パワーシールド
    (0xBC2C, 10, '能量平衡器'),    # エネルギーバランサー
    (0xBC54, 8,  '脱离部件'),      # イグジットパーツ
    (0xBC74, 8,  '超级回复'),      # スーパーリカバー
    (0xBC94, 10, '高速蓄力'),      # ハイスピードチャージ
    (0xBCBC, 10, '连射部件'),      # シューティングパーツ
    (0xBCE4, 8,  '备用增量'),      # スペアエクストラ
    (0xBD04, 7,  '加速部件'),      # ブーストパーツ
    (0xBD20, 7,  '速射部件'),      # ラピッドパーツ
    (0xBD3C, 8,  '激光射击'),      # レーザーショット
    (0xBD5C, 7,  '箭矢射击'),      # アローショット
    (0xBD78, 7,  '自动连射'),      # オートシュート
    (0xBD94, 9,  '备用蓄能'),      # スペアチャージャー
    (0xBDB8, 9,  '疾滑装置'),      # ハイパースライダー
    (0xBDDC, 9,  '能量转换器'),    # エクスチェンジャー
    (0xBE00, 9,  '疾爬装置'),      # ステップブースター
]

# ---------- 菜单 / 选项 / 数量（按 dx 回退切分后的真实分段） ----------
MENU = [
    (0xBE24, 11, '请帮我制作部件'),   # パーツをつくってもらう
    (0xBE50, 3,  '存档'),             # セーブ
    (0xBE5C, 8,  '选项模式'),         # オプションモード
    (0xBE7C, 11, '离开研究所'),       # けんきゅうしょからでる
    (0xBEA8, 2,  '是'),               # はい
    (0xBEB0, 3,  '不要'),             # いいえ
    (0xBEBC, 3,  '取消'),             # やめる
    (0xBEC8, 2,  [DIGIT['4'], ch2cell['个']]),   # 4コ
    (0xBED0, 2,  [DIGIT['5'], ch2cell['个']]),   # 5コ
    (0xBED8, 2,  [DIGIT['6'], ch2cell['个']]),   # 6コ
    (0xBEE0, 2,  [DIGIT['7'], ch2cell['个']]),   # 7コ
]

# 自检：所有汉字都在码表里，且不超过槽位
ALL = PARTS + MENU
for off, n, spec in ALL:
    if isinstance(spec, str):
        miss = sorted(set(spec) - set(ch2cell))
        assert not miss, '%#x 缺字 %s' % (off, miss)
        assert len(spec) <= n, '%#x 中文 %d 字 > %d 槽' % (off, len(spec), n)
    else:
        assert len(spec) <= n


def codes_of(spec, n):
    c = list(spec) if isinstance(spec, list) else [ch2cell[ch] for ch in spec]
    return c + [BLANK] * (n - len(c))


# ---------- 主流程 ----------
files = {n: (l, z) for n, l, z in sc.list_files()}
lba, size = files['STDATA/LABO.PAC']
lab_orig = sc.read_at(V1, lba, size)
lab = bytearray(lab_orig)
print('[load] LABO.PAC LBA=%d size=%#x' % (lba, size), flush=True)

# 1. 补 13 个菜单新字模（只改 LABO 字库，COMNCHAR 不动 → 白框译文不受影响）
FONT_BASE = 0x39800
for ch, cell in extra.items():
    rows = t.render_char(ch, thin=True)
    band, col = divmod(cell, 16)
    base = FONT_BASE + band * 0x800 + col * 8
    for r in range(16):
        lab[base + r * 128: base + r * 128 + 8] = rows[r]
print('[font] LABO 字库重绘 %d 格 @%#x' % (len(extra), FONT_BASE), flush=True)

# 1b. 手工修补 v7 细化崩坏的个别字模
#     实机验收发现 mapB「量」@0x35 经 Zhang-Suen 细化后塌成漏斗/倒三角，
#     部件名「力量护盾」及研究所白框里所有「量」都不可读。
#     改用手绘 12x12 骨架（纯 nib7，不加伴随，蓝框 CLUT 下 nib7 才是可见白色）。
MANUAL_GLYPHS = {
    '量': [
        '................', '................', '................', '................',
        '...########.....', '...#......#.....', '...########.....',
        '...#......#.....', '...########.....', '.############...',
        '...########.....', '...#..##..#.....', '...########.....',
        '...#..##..#.....', '...########.....', '.############...',
    ],
}


def manual_rows(lines):
    assert len(lines) == 16 and all(len(l) == 16 for l in lines)
    rows = []
    for line in lines:
        b = bytearray(8)
        for x, c in enumerate(line):
            if c == '#':
                if x % 2 == 0:
                    b[x // 2] |= 7            # PSX 4bpp: 低半字节=左像素
                else:
                    b[x // 2] |= 7 << 4
        rows.append(bytes(b))
    return rows


for ch, lines in MANUAL_GLYPHS.items():
    cell = ch2cell[ch]
    band, col = divmod(cell, 16)
    base = FONT_BASE + band * 0x800 + col * 8
    for r, row in enumerate(manual_rows(lines)):
        lab[base + r * 128: base + r * 128 + 8] = row
    print('[font] 手工修补崩坏字模 %r @%#x' % (ch, cell), flush=True)

# 2. 改全部记录表（保留属性 / x / y，只改第一个字节）
report = []
for off, n, spec in ALL:
    codes = codes_of(spec, n)
    before = bytes(lab[off + i * 4] for i in range(n))
    for i, c in enumerate(codes):
        lab[off + i * 4] = (c + 0x20) & 0xFF
    report.append((off, n, spec, codes, before))
print('[menu] 改写 %d 段记录（部件名 %d + 菜单 %d）' %
      (len(ALL), len(PARTS), len(MENU)), flush=True)

# 3. 写回镜像（只写差异扇区 + 重算 EDC/ECC）
os.makedirs(OUT_DIR, exist_ok=True)
out_t1 = OUT_DIR + '/Rockman 8 (CN) (Track 1).bin'
shutil.copyfile(V1, out_t1)
SEC, USER = 2352, 24
edited = set()
with open(out_t1, 'r+b') as out:
    for i in range(0, size, 2048):
        new, old = bytes(lab[i:i + 2048]), lab_orig[i:i + 2048]
        if new != old:
            sec = lba + i // 2048
            out.seek(sec * SEC + USER)
            out.write(new)
            edited.add(sec)
    for sec in sorted(edited):
        out.seek(sec * SEC)
        s = bytearray(out.read(SEC))
        assert s[15] == 2 and not (s[18] & 0x20), '扇区 %d 非 form1' % sec
        ps1.fix_sector(s)
        out.seek(sec * SEC)
        out.write(bytes(s))
print('[image] 改写 %d 扇区，EDC/ECC 已重算' % len(edited), flush=True)

# 4. 音轨 + cue
for i, trk in enumerate(['Rockman 8 - Metal Heroes (Japan) (Track 2).bin',
                         'Rockman 8 - Metal Heroes (Japan) (Track 3).bin',
                         'Rockman 8 - Metal Heroes (Japan) (Track 4).bin'], start=2):
    shutil.copyfile(ROOT + '/03_洛克人8/原版/' + trk,
                    OUT_DIR + '/Rockman 8 (CN) (Track %d).bin' % i)
shutil.copyfile(V1_DIR + '/Rockman 8 (CN).cue', OUT_DIR + '/Rockman 8 (CN).cue')

# 5. 输出清单
cell2ch = {v: k for k, v in ch2cell.items()}
with open(OUT_DIR + '/蓝框汉化清单.txt', 'w', encoding='utf-8') as f:
    f.write('完全汉化版3 · 蓝框全部文本（STDATA/LABO.PAC 字符记录表）\n')
    f.write('格式：每字符 4 字节 = [码位+0x20, 属性, x偏移, y偏移]\n')
    f.write('空白槽码位 = %#04x（全零字模）；新增汉字 %d 个\n\n' % (BLANK, len(extra)))
    f.write('新增汉字码位: %s\n' % '  '.join('%s=%#x' % (c, extra[c]) for c in extra))
    f.write('字模修补：mapB「量」@%#x 原为 v7 细化崩坏的漏斗形，已改手绘 12x12 骨架\n\n'
            % ch2cell['量'])
    for title, group in (('一、部件名称（译文来自 STAGE00_剧情与部件_译文.csv 部件名列，逐字未改）', PARTS),
                         ('二、研究所菜单 / 选项 / 数量', MENU)):
        f.write(title + '\n')
        for off, n, spec in group:
            txt = spec if isinstance(spec, str) else '数字+个'
            f.write('  %#06x  %2d 槽  %s\n' % (off, n, txt))
        f.write('\n')
with open(ROOT + '/03_洛克人8/_dbg/mm8/menu_chartable_v3.json', 'w', encoding='utf-8') as f:
    json.dump({'ch2cell': ch2cell, 'extra': extra, 'blank': BLANK},
              f, ensure_ascii=False, indent=1)

# 6. 自检：从成品镜像反向解码，逐段比对中文
print('\n== 自检（从成品镜像反向解码） ==', flush=True)
with open(out_t1, 'rb') as f:
    ok = 0
    for off, n, spec, codes, before in report:
        f.seek((lba + off // 2048) * SEC + USER + off % 2048)
        raw = f.read(n * 4)
        vals = [((raw[i * 4] - 0x20) & 0xff) for i in range(n)]
        assert vals == codes, '菜单 %#x 回读不符' % off
        txt = ''.join('·' if v == BLANK else cell2ch.get(v, '?') for v in vals)
        want = (spec + '·' * (n - len(spec)) if isinstance(spec, str) else
                ''.join('·' if v == BLANK else cell2ch.get(v, '?') for v in codes))
        assert txt == want, '%#x 解码 %s != %s' % (off, txt, want)
        ok += 1
        print('  %#06x → %s' % (off, txt), flush=True)
    print('  %d/%d 段回读一致' % (ok, len(report)), flush=True)
diff = [i for i in range(size) if lab[i] != lab_orig[i]]
print('  LABO.PAC 差异字节 %d，范围 %#x..%#x' % (
    len(diff), min(diff), max(diff)), flush=True)
print('  差异扇区:', sorted(edited), flush=True)
print('\n完成 →', OUT_DIR, flush=True)
