#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""103_完全汉化版2_合成.py —— 在原汁原文版1 基础上补齐「蓝框菜单」汉化。

★ 本轮动态调试（GDB RSP）决定性发现
  蓝框 POLY_FT4 菜单文字不是文本流，而是一张「每字符 4 字节」的排版表：
      记录 = [码位+0x20, 属性, x偏移, y偏移]
  位于 STDATA/LABO.PAC 文件偏移 0xBE00..0xBEE8，运行时加载到 RAM 0x8007E600。
  构造代码 VA 0x800F9284（lhu $t0,($v0)），调用者 0x800F8A38。
  之前所有静态扫描都按「连续码流」搜，因此 0 命中 —— 根因在此。

★ 做法（零扩容、零代码注入、不动任何已有译文）
  1) 补 13 个菜单专用新汉字的字模到 LABO 字库的空闲格（mapB 未分配且非控制/装饰/数字）
  2) 把 10 条菜单记录的第一个字节改成中文码位+0x20，多余槽位填全零格 0x9F
  3) 只重算改动扇区的 EDC/ECC，其余与 v1 逐字节一致

用法: python 103_完全汉化版2_合成.py
"""
import importlib.util as u
import json
import os
import shutil

ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
os.chdir(ROOT)

V1_DIR = ROOT + '/03_洛克人8/成品_原汁原文版1'
OUT_DIR = os.environ.get('MM8_OUT', ROOT + '/03_洛克人8/成品_完全汉化版2')
V1 = V1_DIR + '/Rockman 8 (CN) (Track 1).bin'

_spec = u.spec_from_file_location('t41', ROOT + '/99_公共/工具/41_试验版0号_合成.py')
t = u.module_from_spec(_spec)
_spec.loader.exec_module(t)
sc = t.sc
sc.BIN = V1
_spec31 = u.spec_from_file_location('ps1sector', ROOT + '/99_公共/工具/31_PS1扇区校验.py')
ps1 = u.module_from_spec(_spec31)
_spec31.loader.exec_module(ps1)

# ---------- 码表 ----------
mapB = json.load(open(ROOT + '/03_洛克人8/_dbg/mm8/hack_chartable_B.json',
                      encoding='utf-8'))['ch2cell']
ch2cell = {ch: (int(v, 0) if isinstance(v, str) else v) for ch, v in mapB.items()}

BLANK = 0x9F             # 全零格，作空白字符
# 菜单新汉字专用格（mapB 未分配、非数字/装饰/控制/UI 贴图）
FREE = [0x95, 0x96, 0x9C, 0x9D, 0xA2, 0xA3, 0xA4, 0xA5, 0xA6, 0xA7,
        0xA8, 0xA9, 0xAA, 0xAB, 0xAC, 0xB1, 0xB3, 0xB4, 0xB5, 0xB6]
NEW_CHARS = '请制作存档选项模式研究所是'   # 13 字（含「作」）
assert len(set(NEW_CHARS)) == 13, len(set(NEW_CHARS))
extra = {}
for ch, cell in zip(dict.fromkeys(NEW_CHARS), FREE):
    assert cell not in ch2cell.values(), '格 %#x 已被占用' % cell
    extra[ch] = cell
    ch2cell[ch] = cell
print('[font] 新增 %d 字 → 格 %s' % (
    len(extra), ' '.join('%s=%#x' % (c, extra[c]) for c in extra)), flush=True)

DIGIT = {'4': 0x98, '5': 0x99, '6': 0x9A, '7': 0x9B}

# ---------- 菜单表 ----------
# (文件内偏移, 记录槽数, 中文或码位列表)
MENU = [
    (0xBE00, 9,  '疾爬装置'),                    # ステップブースター
    (0xBE24, 11, '请帮我制作部件'),              # パーツをつくってもらう
    (0xBE50, 3,  '存档'),                        # セーブ
    (0xBE5C, 8,  '选项模式'),                    # オプションモード
    (0xBE7C, 11, '离开研究所'),                  # けんきゅうしょからでる
    (0xBEA8, 2,  '是'),                          # はい
    (0xBEB0, 6,  '不，取消'),                    # いいえ / やめる
    (0xBEC8, 4,  [DIGIT['4'], ch2cell['个'], DIGIT['5'], ch2cell['个']]),  # 4コ5コ
    (0xBED8, 2,  [DIGIT['6'], ch2cell['个']]),                            # 6コ
    (0xBEE0, 2,  [DIGIT['7'], ch2cell['个']]),                            # 7コ
]


def codes_of(spec, n):
    if isinstance(spec, list):
        c = list(spec)
    else:
        c = [ch2cell[ch] for ch in spec]
    if len(c) > n:
        raise SystemExit('中文 %d 字 > 槽位 %d: %s' % (len(c), n, spec))
    return c + [BLANK] * (n - len(c))


# ---------- 主流程 ----------
files = {n: (l, z) for n, l, z in sc.list_files()}
lba, size = files['STDATA/LABO.PAC']
lab_orig = sc.read_at(V1, lba, size)
lab = bytearray(lab_orig)
print('[load] LABO.PAC LBA=%d size=%#x' % (lba, size), flush=True)

# 1. 补字模（只改 LABO 字库，COMNCHAR 不动 → 白框中文不受影响）
FONT_BASE = 0x39800
for ch, cell in extra.items():
    rows = t.render_char(ch, thin=True)
    band, col = divmod(cell, 16)
    base = FONT_BASE + band * 0x800 + col * 8
    for r in range(16):
        lab[base + r * 128: base + r * 128 + 8] = rows[r]
print('[font] LABO 字库重绘 %d 格 @%#x' % (len(extra), FONT_BASE), flush=True)

# 2. 改菜单记录表（保留属性 / x / y 偏移，只改第一个字节）
menu_report = []
for off, n, spec in MENU:
    codes = codes_of(spec, n)
    before = [lab[off + i * 4] for i in range(n)]
    for i, c in enumerate(codes):
        lab[off + i * 4] = (c + 0x20) & 0xFF
    menu_report.append((off, n, spec, codes, before))
    print('[menu] %#x %2d 槽  %s' % (
        off, n, spec if isinstance(spec, str) else '[数字+个]'), flush=True)

# 3. 写回镜像（只写差异扇区 + 重算 EDC/ECC）
os.makedirs(OUT_DIR, exist_ok=True)
out_t1 = OUT_DIR + '/Rockman 8 (CN) (Track 1).bin'
shutil.copyfile(V1, out_t1)
SEC, USER = 2352, 24
edited = set()
with open(out_t1, 'r+b') as out:
    for i in range(0, size, 2048):
        new = bytes(lab[i:i + 2048])
        old = lab_orig[i:i + 2048]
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
with open(OUT_DIR + '/菜单汉化清单.txt', 'w', encoding='utf-8') as f:
    f.write('完全汉化版2 · 蓝框菜单文本（LABO.PAC @0xBE00 字符记录表）\n')
    f.write('格式：每字符 4 字节 = [码位+0x20, 属性, x偏移, y偏移]\n')
    f.write('空白槽码位 = %#04x（全零字模）；新增汉字 %d 个\n\n' % (BLANK, len(extra)))
    f.write('新增汉字码位: %s\n\n' % '  '.join('%s=%#x' % (c, extra[c]) for c in extra))
    for off, n, spec, codes, before in menu_report:
        f.write('%#06x  %2d 槽  %s\n' % (off, n, spec if isinstance(spec, str) else '数字+个'))
        f.write('    原码: %s\n' % ' '.join('%02x' % ((b - 0x20) & 0xff) for b in before))
        f.write('    新码: %s\n' % ' '.join('%02x' % c for c in codes))
        f.write('    写入: %s\n\n' % ' '.join('%02x' % ((c + 0x20) & 0xff) for c in codes))
with open(ROOT + '/03_洛克人8/_dbg/mm8/menu_chartable.json', 'w', encoding='utf-8') as f:
    json.dump({'ch2cell': ch2cell, 'extra': extra, 'blank': BLANK},
              f, ensure_ascii=False, indent=1)

# 6. 自检：反向解码 + 差异范围
print('\n== 自检 ==', flush=True)
with open(out_t1, 'rb') as f:
    for off, n, spec, codes, before in menu_report:
        # 逐条读（每条 4B，只取第一个字节）
        f.seek((lba + off // 2048) * SEC + USER + off % 2048)
        raw = f.read(n * 4)
        vals = [((raw[i * 4] - 0x20) & 0xff) for i in range(n)]
        assert vals == codes, '菜单 %#x 回读不符' % off
        txt = ''.join(next((ch for ch, c in ch2cell.items() if c == v), '□' if v == BLANK else '·')
                      for v in vals)
        print('  %#x → %s' % (off, txt), flush=True)
diff = [i for i in range(size) if lab[i] != lab_orig[i]]
print('  LABO.PAC 差异字节 %d，范围 %#x..%#x' % (
    len(diff), min(diff), max(diff)), flush=True)
print('  差异扇区:', sorted(edited), flush=True)
print('\n完成 →', OUT_DIR, flush=True)
