# -*- coding: utf-8 -*-
"""
第 0 件工具：造练习样本（新手建议先跑一遍这个）
=====================================================================
你手上还没有 ROM，或者不想拿真游戏试错的时候，先跑这个。
它会造出一个假的 GBA ROM 和一份配套的对照表，让你把 02 → 03 → 04
→ 05 → 06 整套流程完整走一遍。走通了，再拿真游戏上手。

产出：
  01_装甲机器人GX/00_原始ROM/练习用_假ROM.gba        1MB 的假 ROM，里面埋了 8 句日文
  01_装甲机器人GX/03_文本_原文译文/练习用_对照表.csv  原文/译文/容量都填好的对照表

用法：
    python 00_造练习样本.py
=====================================================================
"""

import os
import sys
import csv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROM_DIR = os.path.join(ROOT, '01_装甲机器人GX/00_原始ROM')
TXT_DIR = os.path.join(ROOT, '01_装甲机器人GX/03_文本_原文译文')

# 原文 / 译文，故意让其中几条译文超过原文长度，好让你看到 🔴 长什么样
SAMPLE = [
    ('こんにちは、ゆうしゃよ。', '你好，勇者。'),
    ('まおうを たおしに いくのだ！', '去打倒魔王吧！'),
    ('おまえは だれだ？', '你是谁？'),
    ('ここで セーブしますか？', '要在这里保存进度吗？'),
    ('アイテムを てにいれた！', '获得了一个道具！'),
    ('まほうを となえた。', '咏唱了魔法。'),
    ('ダメージを うけた。', '受到了伤害。'),
    ('レベルが あがった！', '等级提升了！'),
]

# 假 ROM 里放这些日文的位置（故意放得七零八落，模拟真实情况）
OFFSETS = [0x001200, 0x004A80, 0x008C10, 0x012400,
           0x01B000, 0x024A40, 0x031880, 0x03C200]

ROM_SIZE = 1024 * 1024


def main():
    os.makedirs(ROM_DIR, exist_ok=True)
    os.makedirs(TXT_DIR, exist_ok=True)

    rom = bytearray(ROM_SIZE)

    # 塞一点 ASCII 噪音，模拟 ROM 里的版本号、厂商标识
    noise = b'NINTENDO GBA SAMPLE BUILD 1.0\x00\x00(c)1999 TEST'
    rom[0x00A0:0x00A0 + len(noise)] = noise

    rows = []
    for i, ((jp, zh), off) in enumerate(zip(SAMPLE, OFFSETS), 1):
        raw = jp.encode('shift_jis')
        end = off + len(raw)
        rom[off:end] = raw
        rom[end] = 0x00                      # 字符串结束符
        rows.append([i, '0x%06X' % off, off, jp, zh])
        # 顺手在中间插一条容易超长的：把"要在这里保存进度吗"翻译拉长
    rows[3][4] = '请问您要在这里保存当前的游戏进度吗？'

    rom_path = os.path.join(ROM_DIR, '练习用_假ROM.gba')
    with open(rom_path, 'wb') as f:
        f.write(rom)

    csv_path = os.path.join(TXT_DIR, '练习用_对照表.csv')
    with open(csv_path, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['编号', '偏移HEX', '偏移DEC', '原文', '译文'])
        w.writerows(rows)

    print('=' * 60)
    print('第 0 步 / 造练习样本')
    print('=' * 60)
    print('  ✅ %s   (1.00 MB，埋了 %d 句日文)'
          % (os.path.relpath(rom_path, ROOT), len(SAMPLE)))
    print('  ✅ %s' % os.path.relpath(csv_path, ROOT))
    print()
    print('  里面故意留了一条超长译文（第 4 条），用来演示 🔴 超长检查。')
    print()
    print('  现在按顺序跑：')
    print('    python tools/02_扫描文本.py 01_装甲机器人GX/00_原始ROM/练习用_假ROM.gba')
    print('    python tools/03_译文长度检查.py 01_装甲机器人GX/03_文本_原文译文/练习用_对照表.csv')
    print('    python tools/04_生成中文点阵字库.py --chars 01_装甲机器人GX/03_文本_原文译文/练习用_对照表.csv')
    print('    python tools/06_写入文本.py 01_装甲机器人GX/00_原始ROM/练习用_假ROM.gba '
          '01_装甲机器人GX/03_文本_原文译文/练习用_对照表.csv 01_装甲机器人GX/01_解包工作区/练习_汉化版.gba')
    print('    python tools/05_生成补丁.py 生成 01_装甲机器人GX/00_原始ROM/练习用_假ROM.gba '
          '01_装甲机器人GX/01_解包工作区/练习_汉化版.gba 01_装甲机器人GX/05_输出补丁/练习_汉化补丁.ips')
    return 0


if __name__ == '__main__':
    sys.exit(main())
