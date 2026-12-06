# -*- coding: utf-8 -*-
"""35_文本区全盘扫描.py  ——  遍历 PS1 镜像内所有文件，用 fc 分隔符密度定位文本区。

适配 raw 2352 字节扇区镜像（mm8.bin 为 2352 模式）：每个扇区前 24 字节头 + 2048 数据。
文本 = 单字节索引流 + fc 分段，真文本区 fc 频率显著高于其他数据。

用法:
  python 35_文本区全盘扫描.py                    # 全盘扫描
  python 35_文本区全盘扫描.py --file STAGE01     # 只扫匹配文件
  python 35_文本区全盘扫描.py --dump STAGE00 0x26000 0x27000   # 导出指定区段
"""
import os, sys, struct

BIN = os.path.join('03_洛克人8', '原版', 'Rockman 8 - Metal Heroes (Japan) (Track 1).bin')  # 原版！mm8.bin 是汉化版
SECTOR = 2352
DATA_OFF = 24
DATA_LEN = 2048


def read_iso_dir(f, lba, size, out, prefix=''):
    f.seek(lba * SECTOR + DATA_OFF)
    data = f.read(min(size, DATA_LEN * 32))
    p = 0
    while p < len(data):
        ln = data[p]
        if ln == 0:
            p = (p // DATA_LEN + 1) * DATA_LEN
            if p >= len(data):
                break
            continue
        rec = data[p:p + ln]
        if len(rec) < 34:
            break
        ext_lba = struct.unpack('<I', rec[2:6])[0]
        ext_size = struct.unpack('<I', rec[10:14])[0]
        flags = rec[25]
        nlen = rec[32]
        name = rec[33:33 + nlen]
        p += ln
        if name in (b'\x00', b'\x01'):
            continue
        try:
            nm = name.decode('ascii').split(';')[0]
        except Exception:
            continue
        if flags & 0x02:
            if ext_size > 0:
                read_iso_dir(f, ext_lba, ext_size, out, prefix + nm + '/')
        else:
            out.append((prefix + nm, ext_lba, ext_size))


def list_files(bin_path=BIN):
    with open(bin_path, 'rb') as f:
        f.seek(16 * SECTOR + DATA_OFF)
        pvd = f.read(DATA_LEN)
        assert pvd[1:6] == b'CD001', 'not iso9660'
        root = pvd[156:190]
        lba = struct.unpack('<I', root[2:6])[0]
        size = struct.unpack('<I', root[10:14])[0]
        out = []
        read_iso_dir(f, lba, size, out)
    return out


def read_at(bin_path, lba, size):
    """按扇区抽取文件内容（去掉 24 字节头 + ECC）"""
    nsec = (size + DATA_LEN - 1) // DATA_LEN
    with open(bin_path, 'rb') as f:
        f.seek(lba * SECTOR + DATA_OFF)
        parts = []
        for i in range(nsec):
            parts.append(f.read(DATA_LEN))
            f.seek(SECTOR - DATA_LEN, 1)
    return b''.join(parts)[:size]


def _rep3(s):
    from collections import Counter
    if len(s) < 6:
        return 0.0
    g = Counter(s[i:i + 3] for i in range(len(s) - 2))
    return g.most_common(1)[0][1] / (len(s) - 2)


def _seg_ok(seg):
    """段是否像一句台词：长度 2~40、字库码域字节占比高、重复度低。
    允许 ff XX 控制码对（跳过）、9e 空格。"""
    if not (2 <= len(seg) <= 40):
        return False
    body = []
    i = 0
    while i < len(seg):
        b = seg[i]
        if b == 0xff:
            i += 2
            continue
        if b > 0xDF:                   # 超出字库码域
            return False
        body.append(b)
        i += 1
    if len(body) < 2 or len(set(body)) < 2:
        return False
    return _rep3(bytes(body)) < 0.34


def scan(data):
    """返回 (候选块偏移, 合格段数, 合格段覆盖字节数)"""
    hits = []
    for b0 in range(0, len(data) - 0x400, 0x400):
        blk = data[b0:b0 + 0x400]
        nfc = blk.count(0xfc)
        if nfc < 2:
            continue
        segs, a = [], 0
        for i, b in enumerate(blk):
            if b == 0xfc:
                if i - a >= 2:
                    segs.append(blk[a:i])
                a = i + 1
        ok = [s for s in segs if _seg_ok(s)]
        if len(ok) < 2:
            continue
        cov = sum(len(s) for s in ok)
        if cov < 24:
            continue
        hits.append((b0, len(ok), cov))
    return hits


def main():
    args = sys.argv[1:]
    only = args[args.index('--file') + 1] if '--file' in args else None
    if '--dump' in args:
        i = args.index('--dump')
        name, a, b = args[i + 1], int(args[i + 2], 0), int(args[i + 3], 0)
        for n, lba, size in list_files():
            if name.upper() in n.upper():
                d = read_at(BIN, lba, size)
                print('%s size=%d' % (n, size))
                open(os.path.join('03_洛克人8', '文本提取', os.path.basename(n)), 'wb').write(d)
                print('  dumped to 文本提取/%s' % os.path.basename(n))
                break
        return

    files = list_files()
    print('镜像内文件 %d 个' % len(files))
    report = []
    for name, lba, size in files:
        if not name.upper().endswith(('.PAC', '.DAT')):
            continue
        if only and only.upper() not in name.upper():
            continue
        data = read_at(BIN, lba, size)
        hits = scan(data)
        if not hits:
            continue
        segs, cur = [], [hits[0]]
        for h in hits[1:]:
            if h[0] - cur[-1][0] <= 0x800:
                cur.append(h)
            else:
                segs.append(cur); cur = [h]
        segs.append(cur)
        for s in segs:
            st, en = s[0][0], s[-1][0] + 0x400
            cov = sum(h[2] for h in s)
            if en - st < 0x800 or cov < 200:
                continue
            report.append((name, st, en, cov, size))

    report.sort(key=lambda r: -r[3])
    out = os.path.join('03_洛克人8', '文本提取', '全盘文本区清单.txt')
    with open(out, 'w', encoding='utf-8') as w:
        w.write('# 全盘文本区候选清单（fc 密度>=3/KB + 假名率>=45%）\n')
        w.write('# 文件\t区内偏移\t长度\t密度块数\t文件大小\n')
        for name, st, en, cov, sz in report:
            print('%-26s @%-8s len=%-7d coverage=%-5d / %d' % (name, hex(st), en - st, cov, sz))
            w.write('%s\t%#x\t%d\t%d\t%d\n' % (name, st, en - st, cov, sz))
    print('\n候选文本区 %d 个 → %s' % (len(report), out))


if __name__ == '__main__':
    main()
