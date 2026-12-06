#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""95_双探针场景映射8h.py —— 一次测清「哪个场景用哪份字库」

★ 背景（2026-11-07 傍晚，用户要求译文禁止同义压缩）
原汁原文译文并集 234 汉字，单份字库上限约 208 格 → 装不下。
但按内容拆：部件说明 P=139 / 开场剧情 S=115 / 研究所 L=161，
  L∪P = 170（恰等于 v7 汉字格数）、S = 115、P∪S = 217。
8f 已证字库「按场景重灌」（标题=LABO、关卡内=COMNCHAR）。
→ 只要能确认「部件说明属于哪一份字库的场景」，就能判定是否零扩容实现原汁原文：
   · 部件说明走 LABO 场景 ⇒ COMNCHAR=S(115)、LABO=L∪P(170) ⇒ 零扩容可行
   · 部件说明走 COMNCHAR ⇒ COMNCHAR 需 217 格 ⇒ 必须扩码域

★ 本版做法（纯数据改动，零运行时代码/零钩子/零显存写入）
基底 = 成品_试验0v7；只改两份字库副本的 14 扇区，其余一律不动：
  · COMNCHAR.PAC @0x2b000 → 全填 0x22（4bpp 亮灰实心）
  · LABO.PAC      @0x39800 → 全填 0x66（4bpp 近黑实心）
两份探针字节值不同 → 存档判读可精确区分；颜色一明一暗 → 截图也能一眼分辨。
文本/exe/指针/其他文件全不动，只重算 28 扇区 EDC/ECC。

★ 判读（96 号）：VRAM (x=0,y=32..255) 每行前 128B
  全 0x22 ⇒ 该场景 = COMNCHAR
  全 0x66 ⇒ 该场景 = LABO
  混合   ⇒ 切换中途
需采：标题页 / 开场剧情对话 / 研究所对话 / 部件说明菜单 / 关卡内。

★ 扇区定位（8f/8g 已实证）
  COMNCHAR.PAC LBA=163764 + 0x2b000/2048 = 163850，14 扇区
  LABO.PAC      LBA=164243 + 0x39800/2048 = 164358，14 扇区

用法: python 95_双探针场景映射8h.py [输出目录]
判读: python 96_双探针8h读取.py <存档.sav>
"""
import os
import shutil
import sys
import importlib.util as _u

BASE_DIR = '03_洛克人8/成品_试验0v7'
BASE = BASE_DIR + '/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_双探针场景映射8h'

SEC, USER = 2352, 24
COM_FONT_LBA = 163764 + 0x2b000 // 2048      # 163850
LAB_FONT_LBA = 164243 + 0x39800 // 2048      # 164358
NFONT_SEC = 0x7000 // 2048                   # 14
PROBE_COM = 0x22                             # 亮灰实心
PROBE_LAB = 0x66                             # 近黑实心


def rd_user(path, lba, nsec):
    with open(path, 'rb') as f:
        out = bytearray()
        for i in range(nsec):
            f.seek((lba + i) * SEC + USER)
            out += f.read(2048)
    return bytes(out)


def main():
    assert os.path.isfile(BASE), '缺 v7 基底: ' + BASE
    com = rd_user(BASE, COM_FONT_LBA, NFONT_SEC)
    lab = rd_user(BASE, LAB_FONT_LBA, NFONT_SEC)
    assert len(com) == len(lab) == 0x7000
    assert com == lab, 'v7 两份字库本应逐字节相同，定位可能有误'
    print('基底校验：COMNCHAR/LABO 字库各 %#xB，逐字节相同 ✓' % len(com))

    os.makedirs(OUT_DIR, exist_ok=True)
    out_t1 = os.path.join(OUT_DIR, 'Rockman 8 (CN) (Track 1).bin')
    shutil.copyfile(BASE, out_t1)

    spec = _u.spec_from_file_location('ps1', '99_公共/工具/31_PS1扇区校验.py')
    ps1 = _u.module_from_spec(spec)
    spec.loader.exec_module(ps1)

    secset = []
    with open(out_t1, 'r+b') as f:
        for base_lba, fill in ((COM_FONT_LBA, PROBE_COM), (LAB_FONT_LBA, PROBE_LAB)):
            block = bytes([fill]) * 0x7000
            for i in range(NFONT_SEC):
                s = base_lba + i
                f.seek(s * SEC + USER)
                f.write(block[i * 2048:(i + 1) * 2048])
                secset.append(s)
        for s in secset:
            f.seek(s * SEC)
            sb = bytearray(f.read(SEC))
            assert sb[15] == 2 and not (sb[18] & 0x20), 'LBA%d 非 Form1!' % s
            ps1.fix_sector(sb)
            f.seek(s * SEC)
            f.write(bytes(sb))
    print('两份字库各 %d 扇区已填探针 (COM=0x%02x LBA%d..%d / LAB=0x%02x LBA%d..%d)，EDC/ECC 重算 %d 扇区'
          % (NFONT_SEC, PROBE_COM, COM_FONT_LBA, COM_FONT_LBA + NFONT_SEC - 1,
             PROBE_LAB, LAB_FONT_LBA, LAB_FONT_LBA + NFONT_SEC - 1, len(secset)))

    # 回读 + EDC 终检
    assert rd_user(out_t1, COM_FONT_LBA, NFONT_SEC) == bytes([PROBE_COM]) * 0x7000, 'COM 回读不符'
    assert rd_user(out_t1, LAB_FONT_LBA, NFONT_SEC) == bytes([PROBE_LAB]) * 0x7000, 'LAB 回读不符'
    with open(out_t1, 'rb') as f:
        for s in secset:
            f.seek(s * SEC)
            sb = f.read(SEC)
            chk = bytearray(sb)
            ps1.fix_sector(chk)
            assert bytes(chk) == sb, 'LBA%d EDC 终检不符' % s
    print('回读校验 + EDC 终检通过 ✓')

    for i in range(2, 5):
        name = 'Rockman 8 (CN) (Track %d).bin' % i
        shutil.copyfile(os.path.join(BASE_DIR, name), os.path.join(OUT_DIR, name))
    cue_src = os.path.join(BASE_DIR, 'Rockman 8 (CN).cue')
    shutil.copyfile(cue_src, os.path.join(OUT_DIR, 'Rockman 8 (CN).cue'))
    print('4 轨 + cue 齐全 → ' + OUT_DIR)


if __name__ == '__main__':
    main()
