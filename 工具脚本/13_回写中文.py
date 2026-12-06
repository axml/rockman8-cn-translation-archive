# -*- coding: utf-8 -*-
"""
13_回写中文.py —— 把译文和字库真正写进 ROM

做四件事：
  1. 按分配表把每条译文编成游戏字节（中文 → 槽位编码，ASCII 原样）
  2. 逐条写回扫描出来的偏移，写入前校验"不会超过原容量"
  3. 把新字库（含 531 个新画的中文字模）覆盖进主字库
  4. 回读校验：重新解码写好的区域，和译文逐字对比

用法：
    python tools/13_回写中文.py

输出：
    01_装甲机器人GX/01_解包工作区/汉化版.gba
"""

import os
import sys
import csv
import struct
import argparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tblutils import norm_char

DEFAULTS = {
    'tbl_addr': 0x3F543E,
    'tbl_end': 0x3F61AA,
    'font_addr': 0x3E7D7E,
}
MAX_EXTRA = 4096


def find_rom(hint='Custom Robo GX'):
    d = os.path.join(ROOT, '01_装甲机器人GX/00_原始ROM')
    for f in os.listdir(d):
        if hint.lower() in f.lower() and f.lower().endswith('.gba'):
            return os.path.join(d, f)
    return None


def trailing_zeros(data, p, limit):
    z = 0
    while p + z < len(data) and data[p + z] == 0 and z < limit:
        z += 1
    return z


def _pair_decodable(data, q):
    """data[q:q+2] 是否是"扫描器也认得"的双字节字符。

    关键：游戏里有一批 NEC 扩展符号（0x8740-0x875D = ①②③…⑩、Ⅰ-Ⅹ），
    游戏字库有它们，但 Python 的 shift_jis 解码器不认。
    扫描器遇到它们会把字符串切断，所以这里扩展空间时也绝不能越过，
    否则会把后面真正的文本用 0x00 填掉 —— 这正是当初"str栈为空"死机的根源。
    """
    if q + 1 >= len(data):
        return False
    lead = data[q]
    if not (0x81 <= lead <= 0x9F or 0xE0 <= lead <= 0xEF):
        return False
    try:
        bytes(data[q:q + 2]).decode('shift_jis')
    except Exception:
        return False
    return True


def usable_span(data, off, blen):
    """这条文本真正能用的字节数（不含结尾的 0x00 终止符）。

    常规情况 = 原文长度 + 尾部对齐零 - 1（留 1 字节当终止符）。
    例外：扫描器有时会把字符串截短（比如"Ⅱ"这种 NEC 符号它不认），
    这时尾部一个零都没有。往前找真正的终止符，中间必须每一对字节
    都是扫描器认得的双字节字符 —— 遇到 0x87xx 之类立刻停手。
    """
    p = off + blen
    z = trailing_zeros(data, p, MAX_EXTRA)
    if z >= 1:
        return blen + z
    q = p
    while _pair_decodable(data, q):
        q += 2
    # 从当前位置到终止符如果全是 NEC 符号（0x87xx），可以吞进来用。
    # 例：「ソルＭｋⅡ」的「Ⅱ」(0x8755) 紧贴终止符 —— 这是本串自己的空间。
    # 但只要中间夹了任何别的字符（说明那是扫描器切出来的"下一段"），就绝不能越。
    r = q
    while r + 1 < len(data) and data[r] == 0x87:
        r += 2
    if r < len(data) and data[r] == 0 and r > q:
        q = r
    if q < len(data) and data[q] == 0 and q > p:
        return q - off
    return blen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rom', default=None)
    ap.add_argument('--alloc', default='01_装甲机器人GX/02_编码表/汉字分配表.csv')
    ap.add_argument('--src', default='01_装甲机器人GX/03_文本_原文译文/译文_全量.csv')
    ap.add_argument('--scan', default=None, help='扫描结果 CSV，默认自动找')
    ap.add_argument('--font', default='01_装甲机器人GX/04_字库/主字库_汉化.bin')
    ap.add_argument('--out', default='01_装甲机器人GX/01_解包工作区/汉化版.gba')
    args = ap.parse_args()

    rom = args.rom or find_rom()
    if not rom or not os.path.exists(rom):
        print('  [×] 找不到 ROM')
        return 1
    data = bytearray(open(rom, 'rb').read())
    orig = bytes(data)

    # ---- 分配表：字符 -> 2 字节编码 ----
    enc = {}
    for r in csv.DictReader(open(os.path.join(ROOT, args.alloc), encoding='utf-8-sig')):
        enc[r['字符']] = struct.pack('>H', int(r['编码HEX'], 16))
    # NEC 扩展符号（①②③…⑩、Ⅰ-Ⅹ、№ 等）：游戏字库原生支持，
    # 按 cp932 原样编码即可，不用另画字模。分配表里有同名条目时以分配表为准。
    for lo in range(0x40, 0x100):
        if lo == 0x7F:
            continue
        try:
            ch = bytes([0x87, lo]).decode('cp932')
        except Exception:
            continue
        enc.setdefault(ch, bytes([0x87, lo]))
    print('  分配表：%d 个字符（含 NEC 符号）' % len(enc))

    # ---- 译文 ----
    trans = {}
    for r in csv.DictReader(open(os.path.join(ROOT, args.src), encoding='utf-8-sig')):
        t = (r.get('译文') or '').strip()
        if t:
            trans[r['原文']] = ''.join(norm_char(c) for c in t)
    print('  译文：%d 条' % len(trans))

    # ---- 扫描结果 ----
    scan_path = args.scan
    if not scan_path:
        import glob
        c = glob.glob(os.path.join(ROOT, '01_装甲机器人GX/03_文本_原文译文', '扫描结果_Custom*.csv'))
        if not c:
            print('  [×] 找不到扫描结果')
            return 1
        scan_path = c[0]
    segs = list(csv.DictReader(open(scan_path, encoding='utf-8-sig')))
    print('  扫描段：%d 段（%s）' % (len(segs), os.path.basename(scan_path)))

    # ---- 逐段回写 ----
    written = skipped_nofile = overflow = badchar = 0
    errors = []

    def encode(text):
        out = bytearray()
        for ch in text:
            ch = norm_char(ch)
            if ord(ch) <= 0x7E:
                out.append(ord(ch))
            elif ch in enc:
                out += enc[ch]
            else:
                return None, ch
        return bytes(out), None

    for s in segs:
        t = trans.get(s['原文'])
        if not t:
            skipped_nofile += 1
            continue
        off = int(s['偏移DEC'])
        blen = int(s['字节数'])
        blob, miss = encode(t)
        if blob is None:
            badchar += 1
            errors.append((off, '缺字符 %r' % miss, s['原文'][:20]))
            continue
        span = usable_span(orig, off, blen)
        if len(blob) + 1 > span:
            overflow += 1
            errors.append((off, '超长 %d>%d' % (len(blob) + 1, span), t[:20]))
            continue
        data[off:off + len(blob)] = blob
        data[off + len(blob):off + span] = b'\x00' * (span - len(blob))
        written += 1

    print()
    print('  ✅ 写入文本段   : %d' % written)
    print('  ⬜ 跳过(无译文) : %d' % skipped_nofile)
    if overflow:
        print('  🔴 超长未写     : %d' % overflow)
    if badchar:
        print('  🔴 缺字符未写   : %d' % badchar)

    # ---- 覆盖字库 ----
    font_path = os.path.join(ROOT, args.font)
    font = open(font_path, 'rb').read()
    fa = DEFAULTS['font_addr']
    data[fa:fa + len(font)] = font
    print('  ✅ 主字库已覆盖 : 0x%X 起 %d 字节' % (fa, len(font)))

    # ---- 回读校验 ----
    n = (DEFAULTS['tbl_end'] - DEFAULTS['tbl_addr']) // 2
    codes = [struct.unpack_from('<H', data, DEFAULTS['tbl_addr'] + 2 * i)[0] for i in range(n)]
    code_char = {}
    for c in codes:
        try:
            code_char[c] = struct.pack('>H', c).decode('shift_jis')
        except Exception:
            try:
                code_char[c] = struct.pack('>H', c).decode('cp932')
            except Exception:
                pass
    # 用分配表覆盖：某个槽位现在代表哪个字，以分配表为准
    for r in csv.DictReader(open(os.path.join(ROOT, args.alloc), encoding='utf-8-sig')):
        slot = int(r['槽号'])
        code_char[codes[slot]] = r['字符']

    def decode(off):
        out = []
        i = off
        while i < len(data) and data[i] != 0:
            b = data[i]
            if 0x20 <= b <= 0x7E:
                out.append(chr(b))
                i += 1
            elif i + 1 < len(data):
                c = (b << 8) | data[i + 1]
                out.append(code_char.get(c, '?'))
                i += 2
            else:
                break
        return ''.join(out)

    mismatch = 0
    checked = 0
    for s in segs:
        t = trans.get(s['原文'])
        if not t:
            continue
        off = int(s['偏移DEC'])
        got = decode(off)
        checked += 1
        if got != t:
            mismatch += 1
            if mismatch <= 5:
                errors.append((off, '回读不符', '%s != %s' % (got[:24], t[:24])))

    print('  ✅ 回读校验     : %d 段，%s'
          % (checked, '全部一致' if mismatch == 0 else '🔴 %d 段不符' % mismatch))

    if errors:
        print()
        print('  问题明细（前 20 条）：')
        for off, why, info in errors[:20]:
            print('    0x%06X  %s  %s' % (off, why, info))

    out = os.path.join(ROOT, args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    open(out, 'wb').write(bytes(data))
    print()
    print('  ✅ 已输出 : %s（%d 字节，与原 ROM 同大小）'
          % (os.path.relpath(out, ROOT), len(data)))
    if overflow or badchar or mismatch:
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
