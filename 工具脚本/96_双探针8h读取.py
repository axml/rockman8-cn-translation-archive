#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""96_双探针8h读取.py —— 判读 8h「场景→字库」映射存档

VRAM 字库区 (x=0, y=32..255, 224 行 × 128B) 逐行归类：
  · 全 0x22 → 该场景用 COMNCHAR.PAC@0x2b000
  · 全 0x66 → 该场景用 LABO.PAC@0x39800
  · 混合    → 切换中途 / 尚未灌入
并对全 VRAM 搜索两种探针块，排除字库被上传到别处的可能。

用法: python 96_双探针8h读取.py <存档.sav> [更多存档...]
"""
import sys
import importlib.util as _u

ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
S8D = ROOT + '/03_洛克人8/_dbg/static8d.py'
V7 = ROOT + '/03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
SEC, USER = 2352, 24
COM_LBA = 163764 + 0x2b000 // 2048
LAB_LBA = 164243 + 0x39800 // 2048
NSEC = 0x7000 // 2048
P_COM, P_LAB = 0x22, 0x66
VRAM_X0, VRAM_Y0, NROW, ROW, VRAM_ROW = 0, 32, 224, 128, 2048


def rd_user(path, lba, nsec):
    with open(path, 'rb') as f:
        out = bytearray()
        for i in range(nsec):
            f.seek((lba + i) * SEC + USER)
            out += f.read(2048)
    return bytes(out)


def font_from_vram(vram):
    return b''.join(vram[(VRAM_Y0 + r) * VRAM_ROW + VRAM_X0:
                         (VRAM_Y0 + r) * VRAM_ROW + VRAM_X0 + ROW]
                    for r in range(NROW))


def load_vram(sav):
    sp = _u.spec_from_file_location('s8d', S8D)
    m = _u.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m.load_vram(sav)


def judge(sav, v7font):
    vram = load_vram(sav)
    got = font_from_vram(vram)
    rows = {P_COM: 0, P_LAB: 0, 'v7': 0, 'zero': 0, 'other': 0}
    for r in range(NROW):
        line = got[r * ROW:(r + 1) * ROW]
        if line == bytes([P_COM]) * ROW:
            rows[P_COM] += 1
        elif line == bytes([P_LAB]) * ROW:
            rows[P_LAB] += 1
        elif line == v7font[r * ROW:(r + 1) * ROW]:
            rows['v7'] += 1
        elif not any(line):
            rows['zero'] += 1
        else:
            rows['other'] += 1
    n_com = sum(1 for x in got if x == P_COM)
    n_lab = sum(1 for x in got if x == P_LAB)
    n_same = sum(1 for a, b in zip(got, v7font) if a == b)

    print('== %s ==' % sav)
    print('  字库区 0x22(COM) %5d B / 0x66(LAB) %5d B / 与v7中文相同 %5d B  (共 %d B)'
          % (n_com, n_lab, n_same, len(got)))
    print('  逐行: COM %3d / LAB %3d / v7中文 %3d / 全零 %3d / 其他 %3d  (共 %d 行)'
          % (rows[P_COM], rows[P_LAB], rows['v7'], rows['zero'], rows['other'], NROW))
    print('  前 16B: %s' % got[:16].hex())

    # 全 VRAM 找两种探针
    for val, name in ((P_COM, 'COM'), (P_LAB, 'LAB')):
        pat = bytes([val]) * ROW
        hits = []
        i = vram.find(pat)
        while i >= 0 and len(hits) < 40:
            hits.append(i)
            i = vram.find(pat, i + 1)
        print('  全 VRAM %s 探针(连续128B) 命中 %d 处，前 5: %s'
              % (name, len(hits), ['0x%06x (y=%d,x_byte=%d)' % (o, o // VRAM_ROW, o % VRAM_ROW)
                                  for o in hits[:5]]))

    top = max((rows[P_COM], 'COMNCHAR'), (rows[P_LAB], 'LABO'),
              (rows['v7'], 'v7中文'), (rows['zero'], '未灌入'))
    if top[0] > NROW * 0.8:
        print('  ⇒ 本场景字库 = %s (%d/%d 行)' % (top[1], top[0], NROW))
    else:
        print('  ⇒ 混合态（切换中途 / 尚未灌入），不做结论')
    print()


def main():
    if len(sys.argv) < 2:
        print('用法: python 96_双探针8h读取.py <存档.sav> [更多存档...]')
        return
    v7font = rd_user(V7, COM_LBA, NSEC)
    for sav in sys.argv[1:]:
        judge(sav, v7font)


if __name__ == '__main__':
    main()
