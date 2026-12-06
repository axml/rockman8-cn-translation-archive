#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""58_光盘文件表.py —— 解析 Track1 的 ISO9660 目录，列出所有文件 LBA/大小"""
import struct
import sys

IMG = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/原版/Rockman 8 - Metal Heroes (Japan) (Track 1).bin'
SEC, USER = 2352, 24
f = open(IMG, 'rb')


def sec_read(lba, n=1):
    f.seek(lba * SEC + USER)
    return f.read(2048 * n)


pvd = sec_read(16)
root = pvd[156:156 + 34]
root_lba = struct.unpack_from('<I', root, 2)[0]
root_size = struct.unpack_from('<I', root, 10)[0]
print('root dir LBA=%d size=%d' % (root_lba, root_size))

files = []


def walk(lba, size, path='', depth=0):
    if depth > 4:
        return
    nsec = (size + 2047) // 2048
    data = sec_read(lba, nsec)
    o = 0
    while o + 1 <= len(data) and o < size:
        ln = data[o]
        if ln == 0:
            o = (o // 2048 + 1) * 2048
            continue
        if o + ln > len(data):
            break
        rec = data[o:o + ln]
        elba = struct.unpack_from('<I', rec, 2)[0]
        esz = struct.unpack_from('<I', rec, 10)[0]
        flags = rec[25]
        nlen = rec[32]
        name = rec[33:33 + nlen]
        if name not in (b'\x00', b'\x01'):
            nm = name.decode('latin1')
            if flags & 2:
                walk(elba, esz, path + '/' + nm, depth + 1)
            else:
                files.append((path + '/' + nm, elba, esz))
        o += ln


walk(root_lba, root_size)
print('文件数', len(files))
for nm, l, s in files:
    print('  %-42s LBA=%-7d size=%#x (%d)' % (nm, l, s, s))
