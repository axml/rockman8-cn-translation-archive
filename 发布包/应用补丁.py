# -*- coding: utf-8 -*-
"""一键应用《洛克人8》汉化补丁（零依赖，只用 Python 标准库）。
把「原版 4 个 Track bin」放到本文件同目录，双击 应用补丁.bat 即可。
"""
import os, sys, struct, hashlib, lzma, shutil

SEC = 2352
MAGIC = b'MM8PATCH'
HERE = os.path.dirname(os.path.abspath(__file__))
ORIG = 'Rockman 8 - Metal Heroes (Japan) (Track 1).bin'
OUT = 'Rockman 8 (CN) (Track 1).bin'
CUE = os.path.join(HERE, 'Rockman 8 (CN).cue')

CUE_TEXT = """FILE "Rockman 8 (CN) (Track 1).bin" BINARY
  TRACK 01 MODE2/2352
    INDEX 01 00:00:00
FILE "Rockman 8 - Metal Heroes (Japan) (Track 2).bin" BINARY
  TRACK 02 AUDIO
    INDEX 00 00:02:00
    INDEX 01 00:02:00
FILE "Rockman 8 - Metal Heroes (Japan) (Track 3).bin" BINARY
  TRACK 03 AUDIO
    INDEX 00 00:02:00
    INDEX 01 00:02:00
FILE "Rockman 8 - Metal Heroes (Japan) (Track 4).bin" BINARY
  TRACK 04 AUDIO
    INDEX 00 00:02:00
    INDEX 01 00:02:00
"""

def main():
    src_path = os.path.join(HERE, ORIG)
    if not os.path.exists(src_path):
        print('找不到原版 Track 1：%s' % src_path)
        print('请把原版 4 个轨道 bin 放到本文件所在目录。')
        return 1
    patch_path = os.path.join(HERE, '汉化补丁.mm8p')
    if not os.path.exists(patch_path):
        print('找不到补丁：%s' % patch_path)
        return 1

    raw = lzma.decompress(open(patch_path, 'rb').read())
    if raw[:8] != MAGIC:
        print('补丁格式不对'); return 1
    p = 8
    o_hash, o_size = raw[p:p+32], struct.unpack_from('<Q', raw, p+32)[0]; p += 40
    d_hash, d_size = raw[p:p+32], struct.unpack_from('<Q', raw, p+32)[0]; p += 40
    n = struct.unpack_from('<I', raw, p)[0]; p += 4
    print('原版 %d 字节, 补丁含 %d 个改动扇区' % (o_size, n))

    src = open(src_path, 'rb').read()
    if len(src) != o_size or hashlib.sha256(src).digest() != o_hash:
        print('★ 原版 Track 1 校验不符：请确认是日版原盘 SLPS-00630，且未被修改过。')
        return 1
    print('原版校验通过')

    out = bytearray(src)
    for i in range(n):
        lba = struct.unpack_from('<I', raw, p)[0]; p += 4
        sec = raw[p:p+SEC]; p += SEC
        out[lba*SEC:lba*SEC+SEC] = sec
    out = bytes(out)
    if len(out) != d_size or hashlib.sha256(out).digest() != d_hash:
        print('★ 生成的成品校验不符，补丁或原版可能损坏'); return 1

    dst = os.path.join(HERE, OUT)
    with open(dst, 'wb') as f: f.write(out)
    with open(CUE, 'w', encoding='utf-8', newline='\n') as f: f.write(CUE_TEXT)
    print('成品校验通过 ✓')
    print('已生成：%s' % dst)
    print('已生成：%s' % CUE)
    print()
    print('用 DuckStation 加载 Rockman 8 (CN).cue 即可。')
    print('注意：Track 2/3/4 三个音轨请保留原版文件名，与 cue 放在同一目录。')
    return 0

if __name__ == '__main__':
    sys.exit(main())
