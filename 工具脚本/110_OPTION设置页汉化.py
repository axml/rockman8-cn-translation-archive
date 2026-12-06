#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""110 号：★第四轮 OPTION 设置页汉化（r4）。

【已实机验证的机制】
  OPTION 页文字 = 逐字符 4B 记录表（LABO.PAC@0x9f28）+ 16×16 4bpp 图块表。
  记录表一字不动，只重绘图块位图即可汉化（试验 F 实机：第 1 行「按键设置」清晰）。

★关键修正（此前 D/E 失败的根因）：
  盘上贴图页按 128B/VRAM 行布局，但盘上 y 比 GPU 的 V0 多 16 行：
    盘上 y=64..79  -> V0=0x30 -> code 00..0f（OPTION MODE + ボタンのせってい）
    盘上 y=80..95  -> V0=0x40 -> code 10..1f
    盘上 y=96..111 -> V0=0x50 -> code 20..2f
    盘上 y=112..127-> V0=0x60 -> code 30..3f
    盘上 y=128..143-> V0=0x70 -> code 40..4f
  => 图块区基址 = 0x58000 + 0x40*128 = 0x58000 + 0x2000（不是 0x1800）
  code c 第 r 行 = 0x58000 + 0x2000 + (c//16)*0x800 + (c%16)*8 + r*128

  OVER.PAC@0x13800 只有字母/数字两条带，没有菜单文字带 -> 无需改。
  C 判别当年生效只因 LABO 的 y64..79 被涂 0x00，与 OVER 无关。

【改写范围】按 option_r4_primmap.txt 的运行时行 -> code 范围：
  0a..0f ボタンのせってい -> 按键设置      (y=36)
  10..14 ロックバスター   -> 洛克炮        (y=54)
  15..19 とくしゅぶき     -> 特殊武器      (y=72)
  1a..1c ジャンプ         -> 跳跃          (y=90)
  1d..1f ひだり           -> 左            (y=126, CSV 未覆盖，补译)
  20..24 ぶきセレクト     -> 武器选择      (y=126 与 y=144 共用同一段)
  25..26 みぎ             -> 右            (y=144, CSV 未覆盖，补译)
  27..2b サウンドモード   -> 声音模式      (y=168 左栏)
  2c..2e ステレオ         -> 立体声        (y=168 右栏 立体声态)
  2f..31 モノラル         -> 单声道        (y=168 右栏 单声道态, CSV 未覆盖补译)
  32..38 せっていしゅうりょう -> 设置结束  (y=184)

【保持原样】
  code 00..09 「OPTION MODE」标题；39..41「PRESS START TO EXIT」；
  >=0x42 的 △□×○/L1/R1/字母图标区；记录表 LABO@0x9f28；OVER.PAC 全部；
  其余所有扇区。

译文一律原汁原文，未做同义压缩/删字；中文短于日文的格填 0x00（透明）。
用法: python 110_OPTION设置页汉化.py [输出目录名]
"""
import importlib.util as u
import os
import shutil
import sys

ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
os.chdir(ROOT)


def mod(path, name):
    sp = u.spec_from_file_location(name, ROOT + '/99_公共/工具/' + path)
    m = u.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


sc = mod('35_文本区全盘扫描.py', 'sc')
ps1 = mod('31_PS1扇区校验.py', 'ps1')
f105 = mod('105_统一字模全量替换.py', 'f105')

SRC = ROOT + '/03_洛克人8/成品_界面汉化版/Rockman 8 (CN) (Track 1).bin'
SRC_DIR = os.path.dirname(SRC)
SEC, USER = 2352, 24
FS = {n: (l, z) for n, l, z in sc.list_files(SRC)}

NAME = 'STDATA/LABO.PAC'
PAGE = 0x58000
BAND0 = 0x40 * 128                 # 0x2000

# (起始 code, 格数, 中文, 日文原文, 备注)
LINES = [
    (0x0a, 6, '按键设置', 'ボタンのせってい', 'y=36 分类标题'),
    (0x10, 5, '洛克炮',   'ロックバスター',   'y=54'),
    (0x15, 5, '特殊武器', 'とくしゅぶき',     'y=72'),
    (0x1a, 3, '跳跃',     'ジャンプ',         'y=90'),
    (0x1d, 3, '左',       'ひだり',           'y=126 补译'),
    (0x20, 5, '武器选择', 'ぶきセレクト',     'y=126/y=144 共用'),
    (0x25, 2, '右',       'みぎ',             'y=144 补译'),
    (0x27, 5, '声音模式', 'サウンドモード',   'y=168 左栏'),
    (0x2c, 3, '立体声',   'ステレオ',         'y=168 右栏 立体声态'),
    (0x2f, 3, '单声道',   'モノラル',         'y=168 右栏 单声道态'),
    (0x32, 7, '设置结束', 'せっていしゅうりょう', 'y=184'),
]

# 必须保持原样的 code（防误改）
KEEP = set(range(0x00, 0x0a)) | set(range(0x39, 0x42)) \
       | set(range(0x42, 0x60))


def tile_off(code, r=0):
    band, col = divmod(code, 16)
    return PAGE + BAND0 + band * 0x800 + col * 8 + r * 128


def build_cells():
    """>{code: 128B 图块内容}。中文短于原文的部分填 0x00 透明。"""
    cells = {}
    for start, n, zh, jp, note in LINES:
        assert len(zh) <= n, '%s 译文 %d 字 > %d 格' % (jp, len(zh), n)
        for i in range(n):
            code = start + i
            assert code not in KEEP, 'code %#x 在保护区' % code
            if i < len(zh):
                cells[code] = b''.join(f105.render_char(zh[i]))
            else:
                cells[code] = b'\x00' * 128
        print('  %#x..%#x %-12s -> %-6s (%d 格/%d 字) %s' % (
            start, start + n - 1, jp, zh, n, len(zh), note), flush=True)
    return cells


def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else '_r4_候选'
    OUT = ROOT + '/03_洛克人8/' + tag
    os.makedirs(OUT, exist_ok=True)
    t1 = OUT + '/Rockman 8 (CN) (Track 1).bin'
    shutil.copyfile(SRC, t1)

    cells = build_cells()
    old = bytes(sc.read_at(SRC, *FS[NAME]))
    buf = bytearray(old)
    for code, blob in sorted(cells.items()):
        assert len(blob) == 128
        for r in range(16):
            off = tile_off(code, r)
            buf[off:off + 8] = blob[r * 8:r * 8 + 8]

    diff = [i for i in range(PAGE + BAND0, PAGE + BAND0 + 0x4000)
            if buf[i] != old[i]]
    print('  改写 %d 字节，code 数 %d' % (len(diff), len(cells)), flush=True)

    lba = FS[NAME][0]
    sec_patch = {}
    for off in diff:
        s, o = lba + off // 2048, off % 2048
        if s not in sec_patch:
            with open(SRC, 'rb') as f:
                f.seek(s * SEC + USER)
                sec_patch[s] = bytearray(f.read(2048))
        sec_patch[s][o] = buf[off]
    print('  扇区 LBA: %s' % sorted(sec_patch), flush=True)

    with open(t1, 'r+b') as f:
        for s, data in sorted(sec_patch.items()):
            f.seek(s * SEC + USER)
            f.write(bytes(data))
        for s in sorted(sec_patch):
            f.seek(s * SEC)
            raw = bytearray(f.read(SEC))
            assert raw[15] == 2 and not (raw[18] & 0x20), '扇区 %d 非 form1' % s
            ps1.fix_sector(raw)
            f.seek(s * SEC)
            f.write(bytes(raw))

    # 回读校验
    nf = {n: (l, z) for n, l, z in sc.list_files(t1)}
    rb = bytes(sc.read_at(t1, *nf[NAME]))
    touched = set()
    for code, blob in cells.items():
        got = b''.join(rb[tile_off(code, r):tile_off(code, r) + 8]
                       for r in range(16))
        assert got == blob, 'code %#x 回读不符' % code
        touched.add(code)
    # 保护区与未列入的 code 必须逐字节原样
    for code in range(0x60):
        if code in touched:
            continue
        for r in range(16):
            o = tile_off(code, r)
            assert rb[o:o + 8] == old[o:o + 8], \
                '未授权 code %#x 第%d行 被改动' % (code, r)
    print('  [校验] %d 格中文回读一致；其余 %d 格与原版逐字节相同' % (
        len(touched), 0x60 - len(touched)), flush=True)

    # 记录表 / OVER.PAC 必须完全没动
    assert rb[0x9f28:0x9f28 + 336] == old[0x9f28:0x9f28 + 336], '记录表被改动'
    ov_old = bytes(sc.read_at(SRC, *FS['STDATA/OVER.PAC']))
    ov_new = bytes(sc.read_at(t1, *nf['STDATA/OVER.PAC']))
    assert ov_old == ov_new, 'OVER.PAC 被改动'
    print('  [校验] 记录表 336B / OVER.PAC 逐字节原样', flush=True)

    for i in range(2, 5):
        src = '%s/Rockman 8 (CN) (Track %d).bin' % (SRC_DIR, i)
        dst = '%s/Rockman 8 (CN) (Track %d).bin' % (OUT, i)
        if os.path.exists(dst):
            os.remove(dst)
        try:
            os.link(src, dst)
        except OSError:
            shutil.copyfile(src, dst)
    shutil.copyfile(SRC_DIR + '/Rockman 8 (CN).cue', OUT + '/Rockman 8 (CN).cue')
    print('[done] -> %s' % OUT, flush=True)


if __name__ == '__main__':
    main()
