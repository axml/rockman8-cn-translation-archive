# -*- coding: utf-8 -*-
"""39_码域使用统计.py：统计 12 个文本区真句段的字节码使用分布。
判定：哪些码在真文本中出现过（必须保留语义）、哪些码空闲（可做扩展字库码）。
在工作区根目录运行。
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib.util as u

_s = u.spec_from_file_location('sc', os.path.join(os.path.dirname(__file__), '35_文本区全盘扫描.py'))
sc = u.module_from_spec(s := _s)
s.loader.exec_module(sc)

REGIONS = [
    ('STAGE00.PAC', 0x26000), ('LABO.PAC', 0xe800),
    ('STAGE01.PAC', 0x4e800), ('STAGE02.PAC', 0x1f000),
    ('STAGE02B.PAC', 0x3a000), ('STAGE03.PAC', 0x1d800),
    ('STAGE03B.PAC', 0x36800), ('STAGE04.PAC', 0x22800),
    ('STAGE04B.PAC', 0x29000), ('STAGE05.PAC', 0x27800),
    ('STAGE05B.PAC', 0x33000), ('STAGE06.PAC', 0x22800),
]

def segments(data, start, length):
    """按 fc 分段，返回 (段内绝对偏移, bytes) 列表"""
    blk = data[start:start + length]
    segs, cur_start, cur = [], 0, []
    for i, b in enumerate(blk):
        if b == 0xfc:
            if cur:
                segs.append((start + cur_start, bytes(cur)))
            cur_start, cur = i + 1, []
        elif cur is not None:
            if cur == [] and b in (0xff,):
                pass
            cur.append(b)
    if cur:
        segs.append((start + cur_start, bytes(cur)))
    return segs

def main():
    use = {}          # code -> 首次出现的 (文件, 偏移)
    total_segs = 0
    files = {n: (lba, size) for n, lba, size in sc.list_files()}
    for fname, off in REGIONS:
        lba, size = files['STDATA/' + fname]
        data = sc.read_at(sc.BIN, lba, size)
        for seg_off, seg in segments(data, off, 0x800):
            # 过滤：真句段（长度 2~40，无 ff 控制组）
            if not (2 <= len(seg) <= 40):
                continue
            if 0xff in seg:
                continue
            total_segs += 1
            for b in seg:
                if b not in use:
                    use[b] = (fname, seg_off)
    print('真句段总数:', total_segs)
    print()
    # 按码域分区报告
    zones = [
        ('00-2D 平假名', 0x00, 0x2e), ('2E-44 平假名浊小', 0x2e, 0x45),
        ('45-72 片假名', 0x45, 0x73), ('73-94 片浊小/图块', 0x73, 0x95),
        ('95-9D 数字', 0x95, 0x9e), ('9E 空格', 0x9e, 0x9f),
        ('9F-AF 空区/字母', 0x9f, 0xb0), ('B0-BF 字母/标点', 0xb0, 0xc0),
        ('C0-CF 标点/空', 0xc0, 0xd0), ('D0-DF 高频汉字', 0xd0, 0xe0),
        ('E0-EF', 0xe0, 0xf0), ('F0-FB', 0xf0, 0xfc),
        ('FD', 0xfd, 0xfe), ('FE', 0xfe, 0xff),
    ]
    for name, a, b in zones:
        used = [c for c in range(a, b) if c in use]
        free = [c for c in range(a, b) if c not in use]
        print('%-16s 用%3d 空%3d' % (name, len(used), len(free)))
        if a >= 0x9f and used:
            print('   已用:', ' '.join('%02X@%s+%x' % (c, use[c][0][:7], use[c][1]) for c in used))
    print()
    print('9F-FC 空闲码合计:', len([c for c in range(0x9f, 0xfc) if c not in use]))

if __name__ == '__main__':
    main()
