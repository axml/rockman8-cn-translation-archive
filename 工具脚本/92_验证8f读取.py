#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""92_验证8f读取.py —— 判读 8f「逐场景字库」验证存档

离线比对存档 VRAM 字库区 (x=0, y=32..255, 每行前 128B) 与两份光盘字库：
  · v7 中文（COMNCHAR，未改）
  · 0x22 全实心（LABO，本版改）
再给出结论：LABO 字库副本到底有没有被灌进 VRAM。

用法: python 92_验证8f读取.py <存档.sav>
"""
import sys
import importlib.util as _u

ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
S8D = ROOT + '/03_洛克人8/_dbg/static8d.py'
V7 = ROOT + '/03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
F8 = ROOT + '/03_洛克人8/成品_逐场景字库验证8f/Rockman 8 (CN) (Track 1).bin'
SEC, USER = 2352, 24
COM_LBA = 163764 + 0x2b000 // 2048
LAB_LBA = 164243 + 0x39800 // 2048
NSEC = 0x7000 // 2048
PROBE = 0x22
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


def main():
    if len(sys.argv) < 2:
        print('用法: python 92_验证8f读取.py <存档.sav>')
        return
    sav = sys.argv[1]

    sp = _u.spec_from_file_location('s8d', S8D)
    s8d = _u.module_from_spec(sp)
    sp.loader.exec_module(s8d)
    vram = s8d.load_vram(sav)
    got = font_from_vram(vram)

    com = rd_user(F8, COM_LBA, NSEC)      # v7 中文
    lab = rd_user(F8, LAB_LBA, NSEC)      # 0x22 实心
    probe = bytes([PROBE]) * 0x7000

    print('== A 镜像侧校验 ==')
    print('  COMNCHAR 字库 (v7 中文) 非零 %d B' % sum(1 for x in com if x))
    print('  LABO 字库              非零 %d B，全 0x%02x = %s'
          % (sum(1 for x in lab if x), PROBE, lab == probe))
    assert lab == probe, 'LABO 字库不是探针图案，镜像有误'

    print()
    print('== B 存档 VRAM 字库区 (x=0, y=32..255, 224 行 × 128B) ==')
    same_com = sum(1 for a, b in zip(got, com) if a == b)
    same_lab = sum(1 for a, b in zip(got, lab) if a == b)
    nz = sum(1 for x in got if x)
    val22 = sum(1 for x in got if x == PROBE)
    print('  非零字节 = %d / %d' % (nz, len(got)))
    print('  0x%02x 字节数 = %d / %d' % (PROBE, val22, len(got)))
    print('  与 v7 中文逐字节相同   = %5d / %d  (%.2f%%)'
          % (same_com, len(got), same_com * 100.0 / len(got)))
    print('  与 LABO 探针逐字节相同 = %5d / %d  (%.2f%%)'
          % (same_lab, len(got), same_lab * 100.0 / len(got)))
    print('  前 32B: %s' % got[:32].hex())

    # 逐行判定（哪几行是探针 / 哪几行是中文）
    rows_lab = rows_com = rows_other = 0
    for r in range(NROW):
        line = got[r * ROW:(r + 1) * ROW]
        if line == lab[r * ROW:(r + 1) * ROW]:
            rows_lab += 1
        elif line == com[r * ROW:(r + 1) * ROW]:
            rows_com += 1
        else:
            rows_other += 1
    print()
    print('== C 逐行归类 ==')
    print('  = LABO 探针的行 %d / %d' % (rows_lab, NROW))
    print('  = v7 中文的行   %d / %d' % (rows_com, NROW))
    print('  两者都不像的行  %d / %d' % (rows_other, NROW))

    # 全 VRAM 找探针块（万一 LABO 上传到别的 VRAM 位置）
    print()
    print('== D 全 VRAM 搜 0x%02x 实心块（排除正常数据）==' % PROBE)
    pat = bytes([PROBE]) * 128
    hits = []
    i = vram.find(pat)
    while i >= 0 and len(hits) < 20:
        hits.append(i)
        i = vram.find(pat, i + 1)
    print('  连续 128B 探针命中 %d 处，前 10 偏移: %s'
          % (len(hits), [hex(x) for x in hits[:10]]))
    if hits:
        for off in hits[:5]:
            print('    0x%06x → VRAM (y=%d, x_byte=%d)'
                  % (off, off // 2048, off % 2048))

    print()
    print('== E 判读 ==')
    if rows_lab > NROW * 0.8:
        print('  ★★ 本场景字库 = LABO 副本（0x%02x 实心）。' % PROBE)
        print('     → 8f 实证：标题/菜单阶段灌入 LABO.PAC@0x39800。')
        print('     → 【单份存档不能定案】须与「关卡内」存档对照：')
        print('       标题=0x22 且 关卡=v7 中文 ⇒ 字库按场景重灌，')
        print('       逐场景字集路线成立，绕开 VRAM 扩容与 tpage 切页。')
    elif rows_com > NROW * 0.8:
        print('  本场景字库 = COMNCHAR 副本（v7 中文）。')
        print('     → 8f 实证：进入关卡后换回 COMNCHAR.PAC@0x2b000。')
        print('     → ★这不是阴性！须与「标题画面」存档对照：')
        print('       标题=0x22 且 关卡=v7 中文 ⇒ 逐场景切换成立；')
        print('       仅当所有场景都是 v7 中文，才是「LABO 冗余、回扩容路线」。')
        print('  ※ 开场动画期的存档字库尚未灌入，会落到「混合/其他」类，属正常。')
    elif rows_other > NROW * 0.8:
        print('  字库区既不是中文也不是探针（%d/%d 行不符）。' % (rows_other, NROW))
        print('     → 可能是存档 VRAM 基址偏移，或字库在别的 VRAM 位置；看 D 节命中。')
    else:
        print('  字库区呈混合状态（探针 %d / 中文 %d / 其他 %d 行）。'
              % (rows_lab, rows_com, rows_other))
        print('     → 可能正在切换中途，或分块灌入；请把「刚进研究所」和')
        print('       「研究所对话稳定后」两份存档都判一次再做结论。')


if __name__ == '__main__':
    main()
