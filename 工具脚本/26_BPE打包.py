# -*- coding: utf-8 -*-
"""
26_BPE打包.py —— 《双界仪》BPE 图像格式编码器（tools/22_BPE解压.py 的逆运算）

作用：把展开后的数据（TIM 图像等）重新压缩成游戏能读的 BPE 载荷。
     这是"把改好的图写回游戏"的最后一块拼图。

算法：贪心字节对编码（Byte Pair Encoding），与主程序 0x8001AA10 的解码逻辑严格对称。

符号槽模型
----------
解码器维护 256 个槽（编号 0..255）。槽 t 的含义：
    left[t] == t     ->  字面量，输出字节 t
    left[t] != t     ->  token，展开为 展开(left[t]) + 展开(right[t])
因此：数据里出现过的字节值 x，必须占用槽 x 做字面量；
      剩下的空槽才能拿来当 token。这就是压缩率的来源。

编码流程
--------
1. 统计数据中出现的字节值 K；空槽 = 补集
2. 贪心：反复挑出最高频的相邻符号对 (a,b)，用空槽 c 表示它，替换全序列
3. 直到空槽用尽或没有重复对
4. 表定义区：[控制字节 n-1][n 个槽的 left (若 left!=t 再写 right)]，每批最多 128 槽
5. 数据段：[u16 符号数][符号流]

用法：
    python tools/26_BPE打包.py --selftest               # 盘上真实块 解码→编码→解码 往返验证
    python tools/26_BPE打包.py <展开.bin> <输出.bpe>     # 打包（输出不含 BPE 头的纯载荷）
"""
import os
import sys
import struct
import importlib.util

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SEG_OUT = 8192          # 每段最大产出字节数（避免 u16 长度溢出）
MIN_FREQ = 4            # 低于该频率的相邻对不作合并（表项 2 字节，省不到 3 字节就亏）


def _serialize_table(left, right):
    """把 left/right 表写成解码器能解析的表定义区（带跳过编码）。

    解码器语义（tools/22_BPE解压.py build_table）：
        控制字节 b：
            b & 0x80 -> 跳过 (b-0x7F) 项（保持恒等=字面量），随后必须定义 1 项
            否则     -> 连续定义 (b+1) 项
        每项：读 left 1 字节；若 left != 槽号再读 right 1 字节
        跳过后槽号恰好 == 0x100 时直接结束本段表
    字面量连续段用 skip 编码：skip(k)+def(1) 共 2 字节覆盖 k+1 槽，
    段末整段字面量可只写一个 skip 收尾。这是原版编码器体积小的关键。
    """
    out = bytearray()
    t = 0
    while t < 256:
        if left[t] != t:                      # token 连续段：全量定义
            j = t
            while j < 256 and left[j] != j:
                j += 1
            n = min(128, j - t)
            out.append(n - 1)
            for s in range(t, t + n):
                out.append(left[s])
                if left[s] != s:
                    out.append(right[s])
            t += n
        else:                                 # 字面量连续段：skip 编码
            j = t
            while j < 256 and left[j] == j:
                j += 1
            L = j - t
            while L > 0:
                if j == 256 and L <= 128:     # 段末收尾：一个 skip 落在 0x100
                    out.append(0x7F + L)
                    t += L
                    L = 0
                    break
                if L == 1:                    # 单项：控制字节 0 = 定义 1 项
                    out.append(0)
                    out.append(left[t])
                    t += 1
                    L = 0
                    break
                k = min(128, L - 1)           # skip k 后紧跟的无控制定义 1 项
                out.append(0x7F + k)
                t += k
                L -= k
                out.append(left[t])
                t += 1
                L -= 1
    return bytes(out)


def compress_segment(data):
    """压缩一段数据（长度 <= SEG_OUT）。返回段字节（表定义区+长度+数据）。"""
    left = list(range(256))
    right = [0] * 256
    used = set(data)                          # 必须保留为字面量的槽
    avail = [c for c in range(255, -1, -1) if c not in used]
    seq = list(data)

    while avail and len(seq) > 1:
        cnt = {}
        for i in range(len(seq) - 1):
            p = (seq[i], seq[i + 1])
            cnt[p] = cnt.get(p, 0) + 1
        best, bf = None, MIN_FREQ - 1
        for p, f in cnt.items():
            if f > bf:
                best, bf = p, f
        if best is None:
            break
        c = avail.pop()
        left[c] = best[0]
        right[c] = best[1]
        a, b = best
        new = []
        i = 0
        n = len(seq)
        while i < n:
            if i < n - 1 and seq[i] == a and seq[i + 1] == b:
                new.append(c)
                i += 2
            else:
                new.append(seq[i])
                i += 1
        seq = new

    if len(seq) > 65535:
        raise ValueError('段内符号数 %d 超过 u16' % len(seq))
    payload = _serialize_table(left, right)
    payload += struct.pack('<H', len(seq))
    payload += bytes(seq)
    stats = dict(sym=len(seq), raw=len(data), table=len(payload) - 2 - len(seq),
                 ntok=sum(1 for t in range(256) if left[t] != t))
    return payload, stats


def bpe_compress(data):
    """压缩任意长度数据，返回 (载荷, 统计)。"""
    out = bytearray()
    st = dict(sym=0, raw=0, table=0, ntok=0, segs=0)
    pos = 0
    while pos < len(data):
        chunk = data[pos:pos + SEG_OUT]
        seg, s = compress_segment(chunk)
        out += seg
        for k in ('sym', 'raw', 'table'):
            st[k] += s[k]
        st['ntok'] = max(st['ntok'], s['ntok'])
        st['segs'] += 1
        pos += len(chunk)
    st['payload'] = len(out)
    return bytes(out), st


def make_bpe_block(expanded, colors=256):
    """把展开数据打包成完整 BPE 块（含 16 字节头）。"""
    payload, st = bpe_compress(expanded)
    head = b'BPE ' + struct.pack('<3I', colors, len(payload), len(expanded))
    st['block'] = len(head) + len(payload)
    return head + payload, st


# ---------------------------------------------------------------- 自检
def _load(rel, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def selftest():
    import glob
    import re
    m = _load('tools/21_PS1解包.py', 'unpack21')
    b = _load('tools/22_BPE解压.py', 'bpe22')
    binp = None
    for name in sorted(os.listdir(m.ROMDIR)):
        d = os.path.join(m.ROMDIR, name)
        if os.path.isdir(d) and re.search(r'Disc\s*1', name, re.I):
            binp = glob.glob(os.path.join(d, '*.bin'))[0]
            break
    img = m.DiscImage(binp)
    files = m.iso_walk(img, struct.unpack('<I', img.iso_block(16)[158:162])[0],
                       struct.unpack('<I', img.iso_block(16)[166:170])[0], '', [])
    pac = None
    for fpath, lba, fsize in files:
        if os.path.basename(fpath).upper() == 'DTPAC.PAC':
            pac = img.read_extent(lba, fsize)
            break
    img.close()

    ents = {n.rstrip('\x00 '): (o, s) for n, o, s in m.dpac_parse(pac)}
    ok = bad = 0
    tot_old = tot_new = 0
    for name in sorted(ents):
        off, sz = ents[name]
        blk = pac[off:off + sz]
        r = m.pac_parse(blk)
        if not r:
            continue
        hdr, ients = r
        shown = 0
        for eid, o, s in ients:
            body = blk[hdr + o:hdr + o + s]
            if body[:4] != b'BPE ':
                continue
            c, p, u = struct.unpack('<3I', body[4:16])
            try:
                data, used = b.decompress_bpe_block(body)
            except Exception as e:
                print('%-8s id=%-3d 解码异常 %s' % (name, eid, e))
                bad += 1
                continue
            new_block, st = make_bpe_block(data, c)
            # 往返：用解码器解我编的块
            back, _ = b.decompress_bpe_block(new_block)
            good = (back == data)
            ok += good
            bad += (not good)
            tot_old += s
            tot_new += len(new_block)
            if shown < 2 or not good:
                print('%-8s id=%-3d 展开%-6d 原块%-6d 新块%-6d (%+.1f%%) 槽%-3d %s'
                      % (name, eid, u, s, len(new_block),
                         (len(new_block) - s) * 100.0 / s, st['ntok'],
                         'OK' if good else '★往返不符'))
            shown += 1
            if shown >= 3:
                break
    print('\n往返通过 %d / 失败 %d' % (ok, bad))
    if tot_old:
        print('体积：原 %d -> 新 %d (%+.1f%%)' %
              (tot_old, tot_new, (tot_new - tot_old) * 100.0 / tot_old))
    return 0 if bad == 0 else 1


if __name__ == '__main__':
    if len(sys.argv) >= 2 and sys.argv[1] == '--selftest':
        sys.exit(selftest())
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    data = open(sys.argv[1], 'rb').read()
    blk, st = make_bpe_block(data)
    open(sys.argv[2], 'wb').write(blk)
    print('展开 %d -> 块 %d 字节（表%d 数据%d 槽%d 段%d）' %
          (len(data), st['block'], st['table'], st['sym'], st['ntok'], st['segs']))
