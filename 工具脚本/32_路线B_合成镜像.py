#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
32_路线B_合成镜像.py —— 原版盘 + 汉化差异 = 完整汉化镜像（保留 XA 音频与 CD 音轨）

原理：
  1. 取 redump 原版 4 轨镜像（轨 1 数据 + 轨 2~4 CD-DA）
  2. 把汉化版的"用户数据差异"逐字节写回轨 1（跳扇区头，只写 2048 用户区）
  3. 对每个被改动的扇区重算 EDC/ECC（tools/31）
  4. 轨 2~4 原样保留 → 过场配音 + 片头片尾曲都在

输出：03_洛克人8/成品_路线B/
"""
import os, sys, json, shutil, struct

sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
from importlib import util as _util

# 直接按路径加载带中文名的 31 号工具
_spec = _util.spec_from_file_location('ps1sector', os.path.join(os.path.dirname(__file__), '31_PS1扇区校验.py'))
ps1 = _util.module_from_spec(_spec)
_spec.loader.exec_module(ps1)

SEC = 2352
USER = 24
ORIG_DIR = '03_洛克人8/原版'
ORIG_T1 = os.path.join(ORIG_DIR, 'Rockman 8 - Metal Heroes (Japan) (Track 1).bin')
HACK = '03_洛克人8/解包工作区/mm8.bin'
MANIFEST = '03_洛克人8/汉化差异清单.json'
OUT_DIR = '03_洛克人8/成品_路线B'
OUT_T1 = os.path.join(OUT_DIR, 'Rockman 8 (CN) (Track 1).bin')
OUT_CUE = os.path.join(OUT_DIR, 'Rockman 8 (CN).cue')


def apply_patch():
    manifest = json.load(open(MANIFEST, encoding='utf-8'))
    # 复制原版轨 1
    print(f'复制原版数据轨 → {OUT_T1}')
    shutil.copyfile(ORIG_T1, OUT_T1)
    total_ranges = 0
    edited_sectors = {}
    with open(OUT_T1, 'r+b') as out:
        for item in manifest:
            name, lba = item['name'], item['lba']
            for (s, e) in item['ranges']:
                # 文件内偏移 → 扇区号 + 用户区偏移
                for off in range(s, e):
                    sec = lba + off // 2048
                    within = USER + off % 2048
                    edited_sectors.setdefault(sec, None)
                    out.seek(sec * SEC + within)
                    out.write(bytes([MANIFEST_DATA[name][off]]))
                total_ranges += 1
            print(f'  {name}: {len(item["ranges"])} 段已写入')
    print(f'共写入 {total_ranges} 段')
    return edited_sectors


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    # 载入汉化版对应文件的用户数据（供逐字节取值）
    global MANIFEST_DATA
    MANIFEST_DATA = {}
    manifest = json.load(open(MANIFEST, encoding='utf-8'))
    hf = open(HACK, 'rb')
    for item in manifest:
        name, lba, size = item['name'], item['lba'], item['size']
        buf = bytearray()
        for i in range((size + 2047) // 2048):
            hf.seek((lba + i) * SEC + USER)
            buf += hf.read(2048)
        MANIFEST_DATA[name] = bytes(buf[:size])
    hf.close()

    edited = apply_patch()
    print(f'受影响扇区 {len(edited)} 个，重算 EDC/ECC...')

    # 重算被改扇区的 EDC/ECC
    fixed = 0
    with open(OUT_T1, 'r+b') as f:
        for sec in sorted(edited):
            f.seek(sec * SEC)
            s = bytearray(f.read(SEC))
            if s[:12] != bytes.fromhex('00ffffffffffffffffffff00'):
                print(f'  ! 扇区 {sec} 同步头异常，跳过')
                continue
            if s[15] != 2 or (s[18] & 0x20):
                print(f'  ! 扇区 {sec} 非 form1 (mode={s[15]} submode={s[18]:#x})，跳过校验重算')
                continue
            ps1.fix_sector(s)
            f.seek(sec * SEC)
            f.write(bytes(s))
            fixed += 1
    print(f'EDC/ECC 已重算 {fixed} 个扇区')

    # 复制 CD 音轨
    tracks = ['Rockman 8 - Metal Heroes (Japan) (Track 2).bin',
              'Rockman 8 - Metal Heroes (Japan) (Track 3).bin',
              'Rockman 8 - Metal Heroes (Japan) (Track 4).bin']
    for i, t in enumerate(tracks, start=2):
        dst = os.path.join(OUT_DIR, f'Rockman 8 (CN) (Track {i}).bin')
        shutil.copyfile(os.path.join(ORIG_DIR, t), dst)
        print(f'CD 音轨 {i} 已复制 → {os.path.basename(dst)}')

    # 生成 CUE
    cue = f'''FILE "Rockman 8 (CN) (Track 1).bin" BINARY
  TRACK 01 MODE2/2352
    INDEX 01 00:00:00
FILE "Rockman 8 (CN) (Track 2).bin" BINARY
  TRACK 02 AUDIO
    INDEX 00 00:00:00
    INDEX 01 00:02:00
FILE "Rockman 8 (CN) (Track 3).bin" BINARY
  TRACK 03 AUDIO
    INDEX 00 00:00:00
    INDEX 01 00:02:00
FILE "Rockman 8 (CN) (Track 4).bin" BINARY
  TRACK 04 AUDIO
    INDEX 00 00:00:00
    INDEX 01 00:02:00
'''
    open(OUT_CUE, 'w', encoding='ascii', newline='\r\n').write(cue)
    print(f'CUE 已生成 → {OUT_CUE}')


if __name__ == '__main__':
    main()
