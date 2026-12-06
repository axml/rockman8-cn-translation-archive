# -*- coding: utf-8 -*-
"""
22_BPE解压.py —— 《双界仪》BPE 图像格式解码器（逆向自主程序 0x8001AA10）

格式（BPE = Byte Pair Encoding，字节对编码）：
    0x00  "BPE "
    0x04  u32 颜色数 (256)
    0x08  u32 载荷大小（压缩后，含表+数据）
    0x0C  u32 展开大小（= 调色板 + 位图）
    0x10 ...  压缩流，由若干「段」组成，直到输出写满展开大小：

每段结构：
    [字节对定义区]  t0 从 0 计数到 0x100：
        读一字节 b：
            b & 0x80  -> 跳过 (b - 0x7F) 个表项，随后定义 1 个字节对
            否则      -> 定义 (b + 1) 个字节对
        每个字节对：left[t0] = 一字节；若 left[t0] != t0 再读一字节 right[t0]；
        left[t0] == t0 表示该值是字面量（跳过项保持恒等映射）
    [u16 输入字节数 n]（小端）
    [n 字节压缩数据]
        每字节：若 left[b] != b，是 token —— 压栈 right[b]、沿 left[b] 深入；
                遇字面量则输出并回退栈（左先右后，深度优先）
    输出未满则重建表开新段。

用法：
    python tools/22_BPE解压.py <bpe文件> <输出.bin>      # 解压单个块
    python tools/22_BPE解压.py --selftest               # 用盘上 CM0 验证
"""
import os
import sys
import struct
import importlib.util

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def bpe_decompress(src, expanded_size):
    """src = 去掉 16 字节头后的压缩流。返回展开后的 bytes。"""
    pos = 0
    left = list(range(256))
    right = [0] * 256
    out = bytearray()

    def build_table():
        nonlocal pos
        left = list(range(256))          # 每段重置：恒等映射 = 字面量
        t0 = 0
        while t0 < 0x100:
            b = src[pos]; pos += 1
            if b & 0x80:
                t0 += b - 0x7F           # 跳过若干项
                if t0 == 0x100:
                    break
                n = 1
            else:
                n = b + 1
            for _ in range(n):
                if t0 >= 0x100:
                    break
                b1 = src[pos]; pos += 1
                left[t0] = b1
                if b1 != t0:
                    right[t0] = src[pos]; pos += 1
                t0 += 1
        return left, right

    while len(out) < expanded_size:
        left, right = build_table()
        n = struct.unpack('<H', src[pos:pos + 2])[0]; pos += 2
        if n == 0:
            continue
        for _ in range(n):
            if len(out) >= expanded_size:
                break
            b = src[pos]; pos += 1
            stack = []
            while True:
                if left[b] != b:                      # token：展开
                    stack.append(right[b])
                    b = left[b]
                else:                                  # 字面量：输出
                    out.append(b)
                    if stack:
                        b = stack.pop()
                        continue
                    break
    return bytes(out[:expanded_size]), pos


def decompress_bpe_block(body):
    """body = 完整 BPE 块（含 16 字节头）。返回 (展开数据, 实际消耗字节数)。"""
    magic, colors, payload, expanded = struct.unpack('<4s3I', body[:16])
    if magic != b'BPE ':
        raise ValueError('不是 BPE 块: %r' % magic)
    data, used = bpe_decompress(body[16:16 + payload], expanded)
    return data, used


# ---------------------------------------------------------------- 自检
def _load_unpack():
    spec = importlib.util.spec_from_file_location(
        'unpack21', os.path.join(ROOT, 'tools', '21_PS1解包.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def selftest():
    import glob
    import re
    m = _load_unpack()
    romdir = m.ROMDIR
    img = None
    for name in sorted(os.listdir(romdir)):
        d = os.path.join(romdir, name)
        if os.path.isdir(d) and re.search(r'Disc\s*1', name, re.I):
            bins = glob.glob(os.path.join(d, '*.bin'))
            img = m.DiscImage(bins[0])
            break
    files = m.iso_walk(img, struct.unpack('<I', img.iso_block(16)[158:162])[0],
                       struct.unpack('<I', img.iso_block(16)[166:170])[0], '', [])
    pac = None
    for fpath, lba, fsize in files:
        if os.path.basename(fpath).upper() == 'CHAR.PAC':
            pac = img.read_extent(lba, fsize)
            break
    ok = bad = 0
    for name, off, sz in m.dpac_parse(pac):
        blk = pac[off:off + sz]
        if not m.pac_parse(blk):
            continue
        hdr, ients = m.pac_parse(blk)
        for eid, o, s in ients:
            body = blk[hdr + o:hdr + o + s]
            if body[:4] != b'BPE ':
                continue
            c, p, u = struct.unpack('<3I', body[4:16])
            try:
                data, used = decompress_bpe_block(body)
                good = (len(data) == u)
                print('%-6s 块%-3d %6d -> %6d  消耗%d/%d  %s'
                      % (name, eid, p, u, used, p, 'OK' if good else '大小不符'))
                ok += good
                bad += (not good)
            except Exception as e:
                print('%-6s 块%-3d 异常: %s' % (name, eid, e))
                bad += 1
            break   # 每个条目只测首块，够验证了
    img.close()
    print('\n通过 %d / 失败 %d' % (ok, bad))
    return 0 if bad == 0 else 1


if __name__ == '__main__':
    if len(sys.argv) >= 2 and sys.argv[1] == '--selftest':
        sys.exit(selftest())
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    body = open(sys.argv[1], 'rb').read()
    data, used = decompress_bpe_block(body)
    open(sys.argv[2], 'wb').write(data)
    print('解压 %d -> %d 字节（消耗 %d）' % (len(body) - 16, len(data), used))
