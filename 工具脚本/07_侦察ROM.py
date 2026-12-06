# -*- coding: utf-8 -*-
"""
第 7 件工具：ROM 侦察报告（拿到新游戏先跑这个）
=====================================================================
在投入任何精力之前，先花 10 秒搞清楚这个游戏"好不好做"。
它会告诉你：游戏是什么、文本是不是明文、值不值得继续。

做这一步的价值：汉化最大的时间浪费，是在一个文本被压缩的游戏上
折腾三天才发现要从头来过。

用法：
    python 07_侦察ROM.py 01_装甲机器人GX/00_原始ROM/xxx.gba
=====================================================================
"""

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

JP_WORDS = ['はい', 'いいえ', 'セーブ', 'アイテム', 'レベル', 'なまえ',
            'ゆうしゃ', 'ゴールド', 'たたかう', 'まほう', 'どうぐ', 'やめる',
            'つづける', 'はじめる', 'ゲーム', 'データ', 'せってい', 'もどる',
            'けってい', 'キャンセル']

CN_WORDS = ['保存', '道具', '等级', '名字', '开始', '继续', '设置', '退出',
            '攻击', '魔法', '取消', '确定', '返回', '存档', '读取', '菜单',
            '装备', '金钱', '战斗', '游戏']

EN_WORDS = ['SAVE', 'ITEM', 'LEVEL', 'NAME', 'START', 'CONTINUE', 'OPTION',
            'EXIT', 'LOAD', 'PRESS', 'GAME', 'DATA', 'CONFIG', 'CANCEL',
            'BACK', 'MAGIC', 'ATTACK', 'MENU', 'GOLD', 'SELECT']

# Shift-JIS 全角假名的字节区间
KANA_RE = re.compile(b'(?:\x82[\xa0-\xf9]|\x83[\x40-\x96]|\x81[\x40-\x97]){6,}')
# GBK 常用汉字的字节区间
HANZI_RE = re.compile(b'(?:[\xb0-\xf7][\xa1-\xfe]){4,}')


def probe(data, words, enc):
    hits = []
    for w in words:
        try:
            b = w.encode(enc)
        except Exception:
            continue
        if len(b) >= 2 and data.count(b) > 0:
            hits.append(w)
    return hits


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1

    path = sys.argv[1]
    if not os.path.isabs(path):
        path = os.path.join(ROOT, path)
    if not os.path.exists(path):
        print('找不到文件：%s' % path)
        return 1

    data = open(path, 'rb').read()
    size_mb = len(data) / 1048576.0

    print('=' * 60)
    print('第 7 步 / ROM 侦察报告')
    print('=' * 60)
    print('  文件  : %s' % os.path.basename(path))
    print('  大小  : %.2f MB' % size_mb)

    if len(data) >= 0xC0:
        title = data[0xA0:0xAC].decode('ascii', 'replace').strip()
        code = data[0xAC:0xB0].decode('ascii', 'replace').strip()
        maker = data[0xB0:0xB2].decode('ascii', 'replace').strip()
        print('  标题  : %s' % title)
        print('  游戏码: %s' % code)
        print('  厂商码: %s' % maker)

    # ---- 1) 字节分布 ----
    print()
    print('【1】字节分布')
    total = max(1, len(data))
    for name, b in (('0x00 空区', 0x00), ('0xFF 空区', 0xFF)):
        n = data.count(bytes([b]))
        print('  %-12s %6d  (%.1f%%)' % (name, n, n * 100.0 / total))
    high = sum(1 for x in data[:400000] if x >= 0x80)
    print('  %-12s %6d  (%.1f%%)  <- 高位字节多说明有大量图形/压缩数据'
          % ('高位字节', high, high * 100.0 / 400000))

    # ---- 2) 明文编码探测 ----
    print()
    print('【2】明文探测（在 ROM 里搜每类语言的常用词）')
    jp_hits = probe(data, JP_WORDS, 'shift_jis')
    cn_hits = probe(data, CN_WORDS, 'gbk')
    en_hits = probe(data, EN_WORDS, 'ascii')

    print('  日文 Shift-JIS : %2d / %d  %s'
          % (len(jp_hits), len(JP_WORDS), '✓' if len(jp_hits) >= 3 else '✗'))
    if jp_hits:
        print('        命中：%s' % '、'.join(jp_hits[:10]))
    print('  中文 GBK       : %2d / %d  %s'
          % (len(cn_hits), len(CN_WORDS), '✓' if len(cn_hits) >= 3 else '✗'))
    if cn_hits:
        print('        命中：%s' % '、'.join(cn_hits[:10]))
    print('  英文 ASCII     : %2d / %d  %s'
          % (len(en_hits), len(EN_WORDS), '✓' if len(en_hits) >= 3 else '✗'))

    kana_blocks = len(KANA_RE.findall(data))
    hanzi_blocks = len(HANZI_RE.findall(data))
    print()
    print('【3】连续文本密度')
    print('  连续 6 个以上全角假名: %d 处  (%.1f 处/MB)'
          % (kana_blocks, kana_blocks / max(0.01, size_mb)))
    print('  连续 4 个以上 GBK 汉字: %d 处  (%.1f 处/MB)'
          % (hanzi_blocks, hanzi_blocks / max(0.01, size_mb)))
    print('        ↑ 这项数字虚高属正常：GBK 汉字用的字节区间与普通二进制')
    print('          数据高度重叠，随机数据也会被算进来。以上面【2】的词')
    print('          命中为准，密度只看【日文】那一行。')

    # ---- 4) 结论 ----
    print()
    print('【4】结论')

    # 判据：词命中是硬证据（随机字节几乎不可能命中 3 个以上的常用词）；
    # 文本密度只用来判断"文本量多不多"，不能单独下结论。
    jp_ok = len(jp_hits) >= 3
    cn_ok = len(cn_hits) >= 3
    en_ok = len(en_hits) >= 3
    density = kana_blocks / max(0.01, size_mb)

    if jp_ok and density >= 5:
        print('  ✅ 容易 —— 文本是明文日文，直接走 02 → 03 → 04 → 06')
        print('     这是最理想的情况，适合拿来练手。')
    elif jp_ok:
        print('  🟡 中等偏易 —— 检测到明文日文，但文本密度只有 %.1f 处/MB。' % density)
        print('     文本量看起来不多。可能是个小品级游戏，')
        print('     也可能大部分文本被压缩、只有零星几处露在外面。')
        print('     先跑 02 扫描一下，看能捞出多少再决定。')
    elif cn_ok:
        print('  🟡 中等 —— 文本是明文中文（可能是国产游戏或已汉化版）')
        print('     如果是已汉化版，通常没有再汉化的必要。')
    elif en_ok:
        print('  🟡 中等 —— 只发现明文英文，没找到日文/中文')
        print('     可能是英文版游戏；也可能是日文版的文本在别处。')
        print('     先跑 02 扫描确认。')
    else:
        print('  🔴 困难 —— 没有找到任何明文文本。')
        print()
        print('     说明这个游戏的文本至少满足下面一条：')
        print('       · 被压缩存储（大型 RPG 的常见做法）')
        print('       · 用了自定义编码（不是 Shift-JIS/GBK）')
        print('       · 文本以位图形式存在（某些游戏把字"画"在图上）')
        print()
        print('     文本密度 %.1f 处/MB 也印证了这一点（明文游戏通常几十以上）。' % density)
        print()
        print('     要继续做，必须先解决"把文本弄出来"这一步：')
        print('       1. 查有没有现成的解包工具/文档')
        print('          —— romhacking.net 搜游戏名')
        print('          —— GitHub 搜 "游戏名 + compression / extract"')
        print('       2. 用 CrystalTile2 打开手动找（它支持 HUFFMAN / LZ77 解压）')
        print('       3. 用 no$gba 调试器断在显示文字处，反查文本地址')
        print()
        print('     ⚠️  建议：先换一个"容易"的游戏把整套流程跑通，')
        print('         再回来啃这种硬骨头。')

    print()
    print('  ' + '-' * 56)
    print('  顺带一提：动手之前先搜一下"游戏名 + 汉化"，')
    print('  很可能已经有现成的汉化版了，能省下几个月。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
