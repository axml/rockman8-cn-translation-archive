# -*- coding: utf-8 -*-
"""
11_生成汉字分配表.py —— 决定"每个中文用哪个编码"

原理：
    游戏渲染文字 = 文本字节 → 查字符表得到字形槽号 → 画字库里第槽号格。
    所以要显示一个中文字，有两条路：
      a) 这个字游戏字符表里本来就有（比如 60% 的常用字日文里也有）
         → 直接复用，字模都不用动，还是原版手绘的高质量字形
      b) 字符表里没有 → 挑一个空闲槽位，把那格字模重画成这个中文字
         → 以后文本里写那个槽位对应的编码，显示出来的就是中文字

    本工具只做"分配"，不动 ROM。输出一份分配表给后面的工具用。

用法：
    python tools/11_生成汉字分配表.py

输出：
    01_装甲机器人GX/02_编码表/汉字分配表.csv   列：字符,槽号,编码HEX,类型
"""

import os
import csv
import struct
import argparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 这几个地址是本作（Custom Robo GX）探明后的字库参数
DEFAULTS = {
    'tbl_addr': 0x3F543E,   # SJIS 码表起点（1718 项，小端升序）
    'tbl_end': 0x3F61AA,
    'font_addr': 0x3E7D7E,  # 主字库起点（2bpp 8x16，32 字节/字形）
}

# 个别字符在游戏字符表里以"近义写法"存在，这里做归一
NORMALIZE = {
    '\uff5e': '\u301c',   # 全角波浪 ～ -> 〜
    '\u2019': "'",
    '\u2018': "'",
}


def find_rom(name_hint='Custom Robo GX'):
    d = os.path.join(ROOT, '01_装甲机器人GX/00_原始ROM')
    for f in os.listdir(d):
        if name_hint.lower() in f.lower() and f.lower().endswith('.gba'):
            return os.path.join(d, f)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rom', default=None)
    ap.add_argument('--src', default='01_装甲机器人GX/03_文本_原文译文/译文_全量.csv')
    ap.add_argument('--out', default='01_装甲机器人GX/02_编码表/汉字分配表.csv')
    ap.add_argument('--tbl-addr', type=lambda x: int(x, 0), default=DEFAULTS['tbl_addr'])
    ap.add_argument('--tbl-end', type=lambda x: int(x, 0), default=DEFAULTS['tbl_end'])
    ap.add_argument('--font-addr', type=lambda x: int(x, 0), default=DEFAULTS['font_addr'])
    args = ap.parse_args()

    rom = args.rom or find_rom()
    if not rom or not os.path.exists(rom):
        print('  [×] 找不到 ROM')
        return 1
    data = open(rom, 'rb').read()

    # ---- 1) 解码游戏字符表 ----
    n = (args.tbl_end - args.tbl_addr) // 2
    codes = [struct.unpack_from('<H', data, args.tbl_addr + 2 * i)[0] for i in range(n)]
    slot_char = []
    for c in codes:
        try:
            slot_char.append(struct.pack('>H', c).decode('shift_jis'))
        except Exception:
            slot_char.append(None)
    char_slot = {}
    for i, ch in enumerate(slot_char):
        if ch is not None and ch not in char_slot:
            char_slot[ch] = i
    kanji_start = next((i for i, c in enumerate(codes) if c >= 0x889F), n)
    print('  字符表 %d 项（符号/假名 %d + 汉字 %d）'
          % (n, kanji_start, n - kanji_start))
    print('  主字库起点 0x%X，每字形 32 字节' % args.font_addr)

    # ---- 2) 收集译文用字 ----
    src = os.path.join(ROOT, args.src)
    rows = list(csv.DictReader(open(src, encoding='utf-8-sig')))
    need = {}
    for r in rows:
        t = (r.get('译文') or '').strip()
        if not t:
            continue
        for ch in t:
            ch = NORMALIZE.get(ch, ch)
            if ord(ch) <= 0x7E:
                continue          # ASCII 单字节，不占字库
            need[ch] = need.get(ch, 0) + 1

    # ---- 3) 分配 ----
    reuse, fresh = [], []
    for ch in need:
        if ch in char_slot:
            reuse.append(ch)
        else:
            fresh.append(ch)
    fresh.sort()

    # 空闲槽位：只用汉字区，且原字符不在本次需保留的集合里
    keep = set(reuse)
    free = [i for i in range(kanji_start, n) if slot_char[i] not in keep]
    if len(free) < len(fresh):
        print('  [×] 空闲槽位 %d 个，但需要 %d 个，塞不下！'
              % (len(free), len(fresh)))
        return 1

    assign = {}
    for ch, slot in zip(fresh, free):
        assign[ch] = slot

    # ---- 4) 写表 ----
    out = os.path.join(ROOT, args.out)
    with open(out, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['字符', '槽号', '编码HEX', '出现次数', '类型'])
        for ch in sorted(need, key=lambda c: -need[c]):
            if ch in char_slot:
                slot = char_slot[ch]
                typ = '复用'
            else:
                slot = assign[ch]
                typ = '新增'
            w.writerow([ch, slot, '%04X' % codes[slot], need[ch], typ])

    print()
    print('  ✅ 需要显示的字符 : %d 种' % len(need))
    print('  ✅ 直接复用原字模 : %d 种（字库不用动）' % len(reuse))
    print('  ✅ 需要新画字模   : %d 种' % len(fresh))
    print('  ✅ 空闲槽位       : %d 个（用了 %d）' % (len(free), len(fresh)))
    print('  ✅ 分配表         : %s' % os.path.relpath(out, ROOT))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
