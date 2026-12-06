# -*- coding: utf-8 -*-
"""
第 5 件工具：生成 / 应用 IPS 补丁
=====================================================================
汉化做完后，你不能直接把自己的汉化版 ROM 发给别人（那等于传播 ROM）。
正确做法是发布一个"补丁文件"：别人拿自己的原版 ROM + 你的补丁，
一键就能得到汉化版。这个脚本负责这一步。

IPS 是 GBA 圈最通用的补丁格式，Lunar IPS、Floating IPS(flips)、
绝大多数模拟器都支持。

用法：
    # 生成补丁
    python 05_生成补丁.py 生成 01_装甲机器人GX/00_原始ROM/原版.gba 01_装甲机器人GX/01_解包工作区/汉化版.gba 01_装甲机器人GX/05_输出补丁/汉化补丁.ips

    # 应用补丁（自己验证补丁对不对）
    python 05_生成补丁.py 应用 01_装甲机器人GX/00_原始ROM/原版.gba 01_装甲机器人GX/05_输出补丁/汉化补丁.ips 01_装甲机器人GX/01_解包工作区/验证.gba

注意：
    IPS 的偏移上限是 16MB。改完的 ROM 超过 16MB 时本工具会拒绝生成，
    请改用 Floating IPS(flips) 生成 BPS 补丁。
=====================================================================
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX_OFFSET = 0xFFFFFF
GAP_MERGE = 8          # 连续两块差异之间小于这么多相同字节，就合成一条记录
MAX_RECORD = 0xFFFF


def make_ips(src, dst):
    if len(dst) < len(src):
        raise RuntimeError('汉化版比原版还小，这不正常（可能是拿错文件了）')
    if len(dst) - 1 > MAX_OFFSET:
        raise RuntimeError('文件超过 16MB，IPS 装不下，请改用 Floating IPS 生成 BPS')

    out = bytearray(b'PATCH')
    n = len(dst)
    i = 0
    records = 0

    while i < n:
        if i < len(src) and src[i] == dst[i]:
            i += 1
            continue

        # 从 i 开始收集一段差异，允许中间夹少量相同字节
        j = i
        gap = 0
        while j < n and (j - i) < MAX_RECORD:
            if j < len(src) and src[j] == dst[j]:
                gap += 1
                if gap >= GAP_MERGE:
                    break
            else:
                gap = 0
            j += 1

        end = j - gap
        if end <= i:
            end = i + 1

        offset = i
        length = end - i
        out += offset.to_bytes(3, 'big')
        out += length.to_bytes(2, 'big')
        out += dst[i:end]
        records += 1
        i = end

    out += b'EOF'
    return bytes(out), records


def apply_ips(src, patch):
    if patch[:5] != b'PATCH':
        raise RuntimeError('这不是一个有效的 IPS 补丁（开头不是 PATCH）')

    out = bytearray(src)
    pos = 5
    n = len(patch)

    while pos < n:
        if patch[pos:pos + 3] == b'EOF':
            break
        offset = int.from_bytes(patch[pos:pos + 3], 'big')
        size = int.from_bytes(patch[pos + 3:pos + 5], 'big')
        pos += 5

        if size == 0:
            rle_len = int.from_bytes(patch[pos:pos + 2], 'big')
            value = patch[pos + 2]
            pos += 3
            data = bytes([value]) * rle_len
        else:
            data = patch[pos:pos + size]
            pos += size

        end = offset + len(data)
        if end > len(out):
            out.extend(b'\x00' * (end - len(out)))
        out[offset:end] = data

    return bytes(out)


def resolve(p):
    return p if os.path.isabs(p) else os.path.join(ROOT, p)


def main():
    if len(sys.argv) < 5:
        print(__doc__)
        return 1

    mode, a, b, c = sys.argv[1], resolve(sys.argv[2]), resolve(sys.argv[3]), resolve(sys.argv[4])

    for p in (a, b):
        if not os.path.exists(p):
            print('找不到文件：%s' % p)
            return 1

    if mode == '生成':
        src = open(a, 'rb').read()
        dst = open(b, 'rb').read()
        print('=' * 60)
        print('第 5 步 / 生成 IPS 补丁')
        print('=' * 60)
        print('  原版  : %s  (%.2f MB)' % (os.path.basename(a), len(src) / 1048576))
        print('  汉化版: %s  (%.2f MB)' % (os.path.basename(b), len(dst) / 1048576))

        patch, records = make_ips(src, dst)

        os.makedirs(os.path.dirname(c), exist_ok=True)
        with open(c, 'wb') as f:
            f.write(patch)

        ratio = len(patch) * 100.0 / max(1, len(dst))
        print()
        print('  ✅ 补丁已生成：%s' % os.path.relpath(c, ROOT))
        print('     补丁大小 %d 字节（%.1f KB），共 %d 处改动，占成品 %.1f%%'
              % (len(patch), len(patch) / 1024.0, records, ratio))
        print()
        print('  建议再做一次验证：')
        print('     python 05_生成补丁.py 应用 %s %s 01_装甲机器人GX/01_解包工作区/验证.gba'
              % (sys.argv[2], sys.argv[4]))
        print('     然后比对 验证.gba 和汉化版是否完全一致。')
        return 0

    elif mode == '应用':
        src = open(a, 'rb').read()
        patch = open(b, 'rb').read()
        out = apply_ips(src, patch)
        os.makedirs(os.path.dirname(c), exist_ok=True)
        with open(c, 'wb') as f:
            f.write(out)
        print('✅ 已应用补丁：%s -> %s  (%d 字节)'
              % (os.path.basename(b), os.path.relpath(c, ROOT), len(out)))
        return 0

    else:
        print(__doc__)
        return 1


if __name__ == '__main__':
    sys.exit(main())
