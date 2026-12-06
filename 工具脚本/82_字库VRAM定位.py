#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""82_字库VRAM定位.py —— 离线定位字库页绝对 VRAM 坐标 + 检验上传落点

用法:
  python 82_字库VRAM定位.py [sav]            定位字库（行距假设扫描）
  python 82_字库VRAM定位.py [sav] mine       找实心方块（POC4 上传痕迹）

VRAM 字节线性: 行距 2048B(=1024 texel), 字节偏移 = y*2048 + x*2
4bpp 打包: 一个半边字 = 4 texel; 字库一行(16 格 × 16 texel) = 128 字节
"""
import struct
import sys

import zstandard as zstd

BIN = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
FONT_LBA0 = 23 + 0x2B000 // 2048
FONT_SECTORS = 0xF000 // 2048
ROW = 128          # 一带一行的字节数
VRAM_ROW = 2048    # VRAM 一行字节数


def read_font():
    """COMNCHAR.PAC 内 FONT_BASE=0x2b000 起 0xF000 字节（经 ISO 文件表定位 LBA）
    ★必须用 v7 成品镜像——sc 默认 BIN 是原版！"""
    import importlib.util as u
    spec = u.spec_from_file_location('sc', '99_公共/工具/35_文本区全盘扫描.py')
    sc = u.module_from_spec(spec); spec.loader.exec_module(sc)
    sc.BIN = BIN                                   # 覆盖为 v7 成品
    files = {n: (l, s) for n, l, s in sc.list_files()}
    lba, sz = files['STDATA/COMNCHAR.PAC']
    pac = sc.read_at(sc.BIN, lba, sz)
    return pac[0x2B000:0x2B000 + 0xF000]


def load_sections(p):
    """按 zstd 帧逐个解，返回 {dsize: [raw, ...]} —— 比拼 blob 可靠"""
    d = open(p, 'rb').read()
    pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
    dc = zstd.ZstdDecompressor()
    out = {}
    rest = d[pos:]
    while len(rest) > 4:
        o = dc.decompressobj()
        try:
            raw = o.decompress(rest[:8 * 1024 * 1024])
        except Exception:
            break
        if not raw:
            break
        out.setdefault(len(raw), []).append(raw)
        if not o.unused_data:
            break
        rest = o.unused_data
    return out


def load_vram(p):
    sec = load_sections(p)
    big = sec.get(0x3A4573)
    if big:
        return big[0][0x28215B:0x28215B + 0x100000]   # 新版式存档 VRAM 基址
    v = sec.get(0x100000)
    if not v:
        print('未找到 VRAM 段，实际段尺寸:',
              ['0x%x×%d' % (k, len(vv)) for k, vv in sorted(sec.items())])
        raise SystemExit(1)
    return v[0]


def u2xy(off):
    return (off % VRAM_ROW) // 2, off // VRAM_ROW


def find_font(vram, font):
    """取多个 16 字节切片，命中原点反推带起点并整带校验"""
    hits = []
    bands = [0, 4, 7, 9, 12, 13]
    for b in bands:
        base = b * 16 * ROW
        for r in (0, 1, 2, 8, 15):
            off_in = base + r * ROW
            for col in (0, 16, 64, 96):
                sl = font[off_in + col: off_in + col + 16]
                if len(set(sl)) < 4 or sl.count(0) > 10:
                    continue
                i = vram.find(sl)
                while i != -1:
                    if (i - col) % 2 == 0 and i >= r * VRAM_ROW:
                        org = i - col - r * VRAM_ROW     # 假定行距 = 1 VRAM 行
                        if org >= 0:
                            got = 0
                            for rr in range(16):
                                s = org + rr * VRAM_ROW
                                if vram[s:s + ROW] == font[base + rr * ROW: base + (rr + 1) * ROW]:
                                    got += 1
                            if got >= 6:
                                hits.append((got, b, org))
                    i = vram.find(sl, i + 2)
    if not hits:
        return None
    hits.sort(reverse=True)
    # 投票：最可信的带起点
    from collections import Counter
    cnt = Counter(h[2] for h in hits if h[0] >= 10)
    best = cnt.most_common(3)
    return hits[:8], best


def scan_font(sav):
    font = read_font()
    vram = load_vram(sav)
    print('COMNCHAR %d B   VRAM %d B' % (len(font), len(vram)))
    # 定案几何：字库页 texels x0..255, y0x20..0x11F；band b 行 r 在 y 0x20+b*16+r，
    # 128B/行。对候选基址做 480 行全比对。
    for VB in (0x28215B, 0x201DDB):
        tot = 0
        per = []
        for b in range(30):
            c = sum(1 for r in range(16)
                    if vram[(0x20 + b * 16 + r) * 2048:(0x20 + b * 16 + r) * 2048 + 128]
                    == font[(b * 16 + r) * 128:(b * 16 + r) * 128 + 128])
            tot += c
            per.append(c)
        print('基址 0x%06X: %d/480 行一致' % (VB, tot))
        if tot >= 200:
            print('★ 字库页 = texel(0,0x20)~(255,0x11F)；CB 格 = 半字列44, y224..239')
            print('  LoadImage rect = (44, 224, 4, 16)  （x 单位=16bpp 像素=texel/4）')


def mine(sav):
    """找 VRAM 中'整行同值'的实心方块：每行前 8 字节全等且非零"""
    vram = load_vram(sav)
    found = []
    for y in range(512):
        base = y * VRAM_ROW
        rowb = vram[base:base + VRAM_ROW]
        i = 0
        while i < VRAM_ROW - 8:
            v = rowb[i]
            if v != 0 and rowb[i:i + 8] == bytes([v]) * 8:
                # 找这一段的长度
                j = i
                while j < VRAM_ROW and rowb[j] == v:
                    j += 1
                if j - i >= 8:
                    # 竖直方向连续同值行数
                    found.append((y, i // 2, j - i, v))
                i = j
            else:
                i += 2
    # 合并：只看竖向 ≥8 行连续同值的
    from collections import defaultdict
    groups = defaultdict(list)
    for y, x, w, v in found:
        groups[(x, w, v)].append(y)
    print('== 实心横条统计（x, 字节宽, 值）→ y 列表 ==')
    n = 0
    for (x, w, v), ys in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        ys.sort()
        # 找连续段
        segs = []
        s = ys[0]
        p = ys[0]
        for y in ys[1:]:
            if y == p + 1:
                p = y
            else:
                segs.append((s, p))
                s = p = y
        segs.append((s, p))
        for a, b in segs:
            if b - a + 1 >= 8:
                print('  x=%3d 宽%3d 值0x%02x  y=%d..%d (%d 行)'
                      % (x, w, v, a, b, b - a + 1))
                n += 1
    if not n:
        print('  无')


def main():
    sav = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/_dbg/存档/poc4_1.sav'
    mode = sys.argv[2] if len(sys.argv) > 2 else 'font'
    if mode == 'mine':
        mine(sav)
    else:
        scan_font(sav)


if __name__ == '__main__':
    main()
