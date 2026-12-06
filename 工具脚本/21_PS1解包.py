# -*- coding: utf-8 -*-
"""
21_PS1解包.py  ——  PlayStation 1 光盘解包工具（《双界仪》/ Soukaigi 及同引擎作品）

把侦察阶段反出来的三层容器结构一次性解开，导出成普通文件，方便后续处理。

容器层级（本作实测）：
    CD 镜像 (.bin/.cue, MODE2/2352)
      └─ ISO9660 文件系统
           ├─ SLPS_012.9x   主程序 (PS-X EXE)
           ├─ *.STR         MDEC 视频流
           ├─ *.XA          XA 音频流
           └─ *.PAC         ★ DPAC 打包
                └─ 条目       ★ 里面又是 "PAC " 子容器
                     └─ BPE   游戏自有图像格式（调色板 + 位图，可能压缩）

DPAC 格式：
    0x00  "DPAC"
    0x04  u32 版本
    0x08  u32 条目数 N
    0x0C  u32 索引表字节数 (== N*16)
    0x10  u32 文件末尾保留区起点 (== 文件大小 - 4096)
    0x14  u32 保留
    0x800 ...  索引表，每条目 16 字节：名字[12] + u16 起始扇区 + u16 扇区数
    （条目首尾相接，无空洞；最后一个条目正好到文件尾）

PAC 子容器格式（字节串 "PAC "）：
    0x00  "PAC "
    0x04  u32 条目数 n
    0x08 ...  每条目 8 字节：u16 id + u24 偏移 + u24 大小
    （偏移相对本容器头部之后的数据区）

用法：
    python tools/21_PS1解包.py --list                  # 只列层级清单
    python tools/21_PS1解包.py --disc 1 --dump         # 解包 Disc1 到 02_双界仪/06_PS1侦察/解包/Disc1/
    python tools/21_PS1解包.py --file DTPAC.PAC --dump # 只解某个 PAC
"""
import os
import re
import sys
import csv
import glob
import struct
import argparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROMDIR = os.path.join(ROOT, '02_双界仪/00_原始ROM')
OUTDIR = os.path.join(ROOT, '02_双界仪/06_PS1侦察')

RAW_SECTOR = 2352
USER_OFF = 24
FORM1_SIZE = 2048
FORM2_SIZE = 2324
ISO_BLOCK = 2048
DPAC_TABLE_OFF = 0x800
DPAC_ENTRY = 16


# ---------------------------------------------------------------- 镜像
class DiscImage:
    def __init__(self, bin_path):
        import mmap
        self.bin_path = bin_path
        self.size = os.path.getsize(bin_path)
        self.sectors = self.size // RAW_SECTOR
        self._f = open(bin_path, 'rb')
        self._mm = mmap.mmap(self._f.fileno(), 0, access=mmap.ACCESS_READ)

    def close(self):
        for o in ('_mm', '_f'):
            try:
                getattr(self, o).close()
            except Exception:
                pass

    def user_data(self, lba):
        b = lba * RAW_SECTOR
        if b + USER_OFF + 4 > self.size:
            return b''
        if self._mm[b + 18] & 0x20:
            return self._mm[b + USER_OFF:b + USER_OFF + FORM2_SIZE]
        return self._mm[b + USER_OFF:b + USER_OFF + FORM1_SIZE]

    def iso_block(self, n):
        d = self.user_data(n)
        return d[:ISO_BLOCK] if len(d) >= ISO_BLOCK else d

    def read_extent(self, lba, size):
        out = bytearray()
        n = 0
        while len(out) < size and lba + n < self.sectors:
            out += self.user_data(lba + n)
            n += 1
        return bytes(out[:size])


# ---------------------------------------------------------------- ISO9660
def iso_parse(blk):
    out = []
    i = 0
    while i < len(blk):
        rl = blk[i]
        if rl == 0:
            i = (i // ISO_BLOCK + 1) * ISO_BLOCK
            continue
        if i + rl > len(blk):
            break
        lba = struct.unpack('<I', blk[i + 2:i + 6])[0]
        size = struct.unpack('<I', blk[i + 10:i + 14])[0]
        flags = blk[i + 25]
        nl = blk[i + 32]
        name = blk[i + 33:i + 33 + nl].decode('ascii', 'replace')
        i += rl
        if nl == 1 and name in ('\x00', '\x01'):
            continue
        out.append((re.sub(r';\d+$', '', name), lba, size, bool(flags & 2), ''))
    return out


def iso_walk(img, lba, size, path, acc, depth=0):
    if depth > 8:
        return acc
    for name, elba, esize, isdir, _ in iso_parse(img.read_extent(lba, size)):
        full = (path + '/' + name) if path else name
        if isdir:
            iso_walk(img, elba, esize, full, acc, depth + 1)
        else:
            acc.append((full, elba, esize))
    return acc


# ---------------------------------------------------------------- DPAC / PAC
def dpac_parse(data):
    """返回 [(name, offset_bytes, size_bytes)]，offset 相对 data 起点。"""
    if data[:4] != b'DPAC':
        return None
    cnt = struct.unpack('<I', data[8:12])[0]
    ents = []
    for i in range(cnt):
        e = data[DPAC_TABLE_OFF + i * DPAC_ENTRY:DPAC_TABLE_OFF + (i + 1) * DPAC_ENTRY]
        name = e[:12].decode('ascii', 'replace').rstrip('\x00 ')
        sec, nsec = struct.unpack('<HH', e[12:16])
        ents.append((name, sec * ISO_BLOCK, nsec * ISO_BLOCK))
    return ents


def pac_parse(data):
    """解析 "PAC " 子容器。返回 [(id, offset, size)]，offset 相对数据区（头部之后）。"""
    if data[:4] != b'PAC ':
        return None
    n = struct.unpack('<I', data[4:8])[0]
    hdr = 8 + n * 8
    ents = []
    for i in range(n):
        e = data[8 + i * 8:8 + (i + 1) * 8]
        eid = struct.unpack('<H', e[0:2])[0]
        off = e[2] | (e[3] << 8) | (e[4] << 16)
        size = e[5] | (e[6] << 8) | (e[7] << 16)
        ents.append((eid, off, size))
    return hdr, ents


def bpe_info(data, off):
    """若 off 处是 BPE 块，返回 (颜色数, 载荷大小, 展开大小)。"""
    if data[off:off + 4] != b'BPE ':
        return None
    c, p, u = struct.unpack('<3I', data[off + 4:off + 16])
    return c, p, u


def dump_pac(pac_bytes, outdir, prefix):
    """把一个 "PAC " 容器里的子块导出。返回导出清单。"""
    r = pac_parse(pac_bytes)
    if not r:
        return []
    hdr, ents = r
    os.makedirs(outdir, exist_ok=True)
    rows = []
    for eid, off, size in ents:
        body = pac_bytes[hdr + off:hdr + off + size]
        info = bpe_info(pac_bytes, hdr + off)
        ext = '.bpe' if info else '.bin'
        name = '%s_%02d%s' % (prefix, eid, ext)
        with open(os.path.join(outdir, name), 'wb') as fo:
            fo.write(body)
        row = dict(名字=name, 字节=len(body),
                   BPE颜色=info[0] if info else '',
                   BPE载荷=info[1] if info else '',
                   BPE展开=info[2] if info else '')
        rows.append(row)
    return rows


def main():
    ap = argparse.ArgumentParser(description='PS1 光盘解包（DPAC/PAC/BPE）')
    ap.add_argument('--disc', type=int, default=None)
    ap.add_argument('--file', default=None, help='只处理某个 PAC（如 DTPAC.PAC）')
    ap.add_argument('--dump', action='store_true', help='真正导出文件')
    ap.add_argument('--list', action='store_true', help='只列清单')
    args = ap.parse_args()
    if not (args.dump or args.list):
        args.list = True

    discs = []
    for name in sorted(os.listdir(ROMDIR)):
        d = os.path.join(ROMDIR, name)
        if not os.path.isdir(d):
            continue
        m = re.search(r'Disc\s*(\d+)', name, re.I)
        idx = int(m.group(1)) if m else 0
        if args.disc is not None and idx != args.disc:
            continue
        bins = glob.glob(os.path.join(d, '*.bin'))
        if bins:
            discs.append((idx, bins[0]))

    all_rows = []
    for idx, binp in discs:
        img = DiscImage(binp)
        files = iso_walk(img, struct.unpack('<I', img.iso_block(16)[158:162])[0],
                         struct.unpack('<I', img.iso_block(16)[166:170])[0], '', [])
        print('=' * 70)
        print('Disc %d  %s   (ISO 文件 %d 个)' % (idx, os.path.basename(binp), len(files)))
        for fpath, lba, fsize in files:
            base = os.path.basename(fpath).upper()
            if not base.endswith('.PAC'):
                continue
            if args.file and base != args.file.upper():
                continue
            data = img.read_extent(lba, fsize)
            ents = dpac_parse(data)
            print('  %-14s %9d 字节  DPAC 条目 %d 个' %
                  (base, fsize, len(ents) if ents else 0))
            if not ents:
                continue
            for name, off, sz in ents:
                blk = data[off:off + sz]
                inner = pac_parse(blk)
                info = None
                if inner:
                    hdr, ients = inner
                    if ients:
                        info = bpe_info(blk, hdr + ients[0][1])
                line = '     %-8s %8d 字节' % (name, sz)
                if inner:
                    line += '  -> PAC 子块 %d 个' % len(inner[1])
                if info:
                    line += '  首块 BPE %d色 %d→%d' % info
                print(line)
                all_rows.append(dict(碟=idx, 容器=base, 条目=name, 字节=sz,
                                     子块数=len(inner[1]) if inner else 0,
                                     BPE颜色=info[0] if info else '',
                                     BPE载荷=info[1] if info else '',
                                     BPE展开=info[2] if info else ''))
                if args.dump:
                    sub = os.path.join(OUTDIR, '解包', 'Disc%d' % idx, base,
                                       name.rstrip('\x00 '))
                    if inner:
                        subrows = dump_pac(blk, sub, name)
                        for sr in subrows:
                            all_rows.append(dict(碟=idx, 容器='%s/%s' % (base, name),
                                                 条目=sr['名字'], 字节=sr['字节'],
                                                 子块数=0, BPE颜色=sr['BPE颜色'],
                                                 BPE载荷=sr['BPE载荷'],
                                                 BPE展开=sr['BPE展开']))
                    else:
                        os.makedirs(sub, exist_ok=True)
                        with open(os.path.join(sub, name + '.bin'), 'wb') as fo:
                            fo.write(blk)
        img.close()

    if all_rows:
        os.makedirs(OUTDIR, exist_ok=True)
        p = os.path.join(OUTDIR, '解包清单.csv')
        cols = ['碟', '容器', '条目', '字节', '子块数', 'BPE颜色', 'BPE载荷', 'BPE展开']
        with open(p, 'w', encoding='utf-8-sig', newline='') as fo:
            w = csv.DictWriter(fo, fieldnames=cols)
            w.writeheader()
            for r in all_rows:
                w.writerow({k: r.get(k, '') for k in cols})
        print('\n清单 -> %s' % os.path.relpath(p, ROOT))
    return 0


if __name__ == '__main__':
    sys.exit(main())
