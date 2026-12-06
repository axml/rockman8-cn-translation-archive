#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""59_资源表与CD读取.py —— 解析 exe 内资源表(12字节/条) + 定位引用它的代码 + 找 CD 寄存器访问"""
import struct
import sys

SEC, USER, LBA = 2352, 24, 23
IMG = '03_洛克人8/原版/Rockman 8 - Metal Heroes (Japan) (Track 1).bin'
LINK = 0x800C0000

f = open(IMG, 'rb')
buf = bytearray()
off, n = 0, 0x800 + 0x112000
while n > 0:
    sec = LBA + off // 2048
    wi = off % 2048
    take = min(n, 2048 - wi)
    f.seek(sec * SEC + USER + wi)
    buf += f.read(take)
    off += take
    n -= take
code = bytes(buf)[0x800:]
N = len(code) // 4
w = [struct.unpack_from('<I', code, i * 4)[0] for i in range(N)]


def va_of(off):
    return LINK + off


# ---------- 1. 找表起点：向上/下扫描 12 字节结构 ----------
TABLE_OFF = 0x77460  # COMNCHAR 条目起点（已确认 [2, 163764, 0x3a000]）


def looks_entry(o):
    if o < 0 or o + 12 > len(code):
        return False
    t, lba, sz = struct.unpack_from('<III', code, o)
    return t in (2, 3, 4, 5, 6, 0x0D, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16) and 16 <= lba <= 200000 and 0 < sz <= 0x2000000


start = TABLE_OFF
while looks_entry(start - 12):
    start -= 12
end = TABLE_OFF
while looks_entry(end):
    end += 12
print('资源表: 文件 off 0x%06x ~ 0x%06x, 共 %d 条, VA=%08x' % (start, end, (end - start) // 12, va_of(start)))
print('  %-4s %-4s %-8s %-10s %s' % ('idx', 'type', 'LBA', 'size', 'sectors'))
for i, o in enumerate(range(start, end, 12)):
    t, lba, sz = struct.unpack_from('<III', code, o)
    print('  %-4d %-4d %-8d %-10d %d' % (i, t, lba, sz, (sz + 2047) // 2048))

# ---------- 2. 找引用该表的代码 ----------
tab_va = va_of(start)
print('\n引用表地址(lui/addiu 组合) 搜索:')
base_hi = (tab_va + 0x8000) >> 16
hits = []
for i, x in enumerate(w):
    op = x >> 26
    if op == 0x0F and (x & 0xFFFF) == (base_hi & 0xFFFF):
        # 附近 8 条内看有无 addiu 低半
        for k in range(i, min(N, i + 10)):
            y = w[k]
            if (y >> 26) == 0x09 and ((y >> 16) & 0x1F) == ((w[i] >> 16) & 0x1F):
                lo = y & 0xFFFF
                if lo >= 0x8000:
                    lo -= 0x10000
                addr = (base_hi << 16) + lo
                if abs(addr - tab_va) < 0x200:
                    hits.append(va_of(i * 4))
                break
print('  候选:', [hex(h) for h in hits[:20]], '共', len(hits))

# ---------- 3. CD 寄存器访问 (0x1F801800~0x1803) ----------
print('\nCD 寄存器访问点:')
cnt = 0
for i, x in enumerate(w):
    op = x >> 26
    imm = x & 0xFFFF
    if op in (0x20, 0x21, 0x23, 0x24, 0x25, 0x28, 0x29, 0x2A, 0x2B) and 0x1800 <= imm <= 0x1803:
        print('   %08x  %08x' % (va_of(i * 4), x))
        cnt += 1
    elif op in (0x09, 0x0D) and imm == 0x1800:
        print('   %08x  %08x (addiu imm 0x1800)' % (va_of(i * 4), x))
        cnt += 1
print('  共', cnt)
