#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
33_路线B_校验.py —— 合成镜像严格审计

检查项：
 1. 三个被汉化文件：新镜像 vs 汉化版，用户数据必须 100% 一致（译文没丢）
 2. 新镜像 vs 原版：差异扇区必须全部落在 18 个已知编辑扇区内（无越界写入）
 3. XA 子头完整性：新镜像 form2 音频扇区数量应与原版一致（音频通道活着）
 4. CD 音轨 2~4 与原版逐字节一致
"""
import os, sys, json, struct

SEC, USER = 2352, 24
ORIG_T1 = '03_洛克人8/原版/Rockman 8 - Metal Heroes (Japan) (Track 1).bin'
HACK = '03_洛克人8/解包工作区/mm8.bin'
NEW_T1 = '03_洛克人8/成品_路线B/Rockman 8 (CN) (Track 1).bin'
MANIFEST = '03_洛克人8/汉化差异清单.json'


def user_data(f, lba, size):
    buf = bytearray()
    for i in range((size + 2047) // 2048):
        f.seek((lba + i) * SEC + USER)
        buf += f.read(2048)
    return bytes(buf[:size])


def main():
    manifest = json.load(open(MANIFEST, encoding='utf-8'))
    fo, fh, fn = open(ORIG_T1, 'rb'), open(HACK, 'rb'), open(NEW_T1, 'rb')
    ok = True

    print('=== 检查 1：译文是否完整写入 ===')
    for item in manifest:
        name, lba, size = item['name'], item['lba'], item['size']
        a = user_data(fh, lba, size)
        b = user_data(fn, lba, size)
        same = a == b
        ok &= same
        print(f'  {name:16s} 汉化版 vs 新镜像: {"✅ 完全一致" if same else "❌ 不一致"}')

    print('\n=== 检查 3：XA 音频扇区存活情况 ===')
    def count_form2(path):
        f = open(path, 'rb')
        n = f.seek(0, 2) // SEC
        f.seek(0)
        c = 0
        for i in range(n):
            f.seek(i * SEC + 16)
            sh = f.read(8)
            if sh[2] & 0x20:
                c += 1
        f.close()
        return c
    o2 = count_form2(ORIG_T1)
    n2 = count_form2(NEW_T1)
    print(f'  原版 form2 音频扇区: {o2}')
    print(f'  新镜像 form2 音频扇区: {n2}  {"✅" if o2 == n2 else "❌"}')

    print('\n=== 检查 4：CD 音轨对比 ===')
    for i in (2, 3, 4):
        p1 = f'03_洛克人8/原版/Rockman 8 - Metal Heroes (Japan) (Track {i}).bin'
        p2 = f'03_洛克人8/成品_路线B/Rockman 8 (CN) (Track {i}).bin'
        s1, s2 = os.path.getsize(p1), os.path.getsize(p2)
        same = open(p1, 'rb').read() == open(p2, 'rb').read()
        ok &= same
        print(f'  轨 {i}: {s1/1048576:.1f}MB {"✅ 一致" if same else "❌ 不一致"}')

    print('\n=== 检查 2：越界写入审计 ===')
    # 允许改动的扇区：从 manifest 的花括号范围反推
    allowed = set()
    for item in manifest:
        for (s, e) in item['ranges']:
            for off in range(s, e):
                allowed.add(item['lba'] + off // 2048)
    nsec_o = os.path.getsize(ORIG_T1) // SEC
    nsec_n = os.path.getsize(NEW_T1) // SEC
    assert nsec_o == nsec_n, '扇区数不一致'
    bad = []
    for i in range(nsec_o):
        fo.seek(i * SEC)
        a = fo.read(SEC)
        fn.seek(i * SEC)
        b = fn.read(SEC)
        if a != b and i not in allowed:
            bad.append(i)
    print(f'  允许改动 {len(allowed)} 扇区，实际越界改动 {len(bad)} 个 {"✅" if not bad else "❌ " + str(bad[:10])}')
    ok &= not bad

    # 额外：编辑扇区的子头必须与原版完全一致（不能碰子头！）
    print('\n=== 附加检查：编辑扇区的子头未被破坏 ===')
    sub_bad = []
    for i in sorted(allowed):
        fo.seek(i * SEC + 12)
        a = fo.read(12)
        fn.seek(i * SEC + 12)
        b = fn.read(12)
        if a != b:
            sub_bad.append(i)
    print(f'  子头/头差异: {len(sub_bad)} 个 {"✅" if not sub_bad else "❌ " + str(sub_bad)}')
    ok &= not sub_bad

    print('\n' + ('✅ 全部检查通过' if ok else '❌ 存在问题，需修复'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
