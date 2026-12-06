#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""94_块ID开关验证8g.py —— 判定 PAC 块 ID 是否决定「字库是否灌入 VRAM」

★ 背景（2026-11-07，8f 之后）
  8f 实证：标题/菜单阶段 VRAM 字库 = LABO.PAC@0x39800，关卡内 = COMNCHAR.PAC@0x2b000，
  字库按场景重灌成立。新路线唯一硬门槛 = 能否给 STAGE 系 PAC 增加 id=0x0101 块。
  static8j：全盘 64 PAC 只有 COMNCHAR / LABO 含 0x0101（各 0x18000），
            STAGE 系只有 0x0102 / 0x0103。
  static8k：exe 里 0x0101 的立即数比较全是屏幕坐标裁剪（257 像素），
            没有块 ID 分发器、没有块表遍历循环 → 静态追不到，改做实验判定。

★ 本版做法（零位移、4 字节改动）
  基底 = 成品_逐场景字库验证8f（LABO 字库 0x22 实心探针，COMNCHAR 保持 v7 中文）
  只改 LABO.PAC 头里「块14」的 ID：0x0101 → 0x0105（全盘未使用的 ID）
    · 块大小 0x18000 不变、字库内容 0x22 不变、count/total 不变、文件长度不变
    · 其余 3 轨 / cue / exe / 文本全部不动
    · 只重算 LABO 文件头所在扇区 (LBA 164243) 的 EDC/ECC

  LABO 头：count@0x00=17，块表 @0x08 起每项 8B (u32 id, u32 size)
           块14 在 0x08+14*8 = 0x78 → 原值 01 01 00 00 00 80 01 00

★ 判读（92 号读取器，标题页存档）
  | 标题页 VRAM 字库区 | 结论 |
  |---|---|
  | 224 行 = 0x22 探针 | 块 ID 无关 → 加载器按块序号/固定偏移取字库 → 加块路线存疑 |
  | 224 行 = v7 中文   | ★ 块 ID 是开关 → 改 ID 后 LABO 字库不再灌入 → 加块路线可行 |
  | 全零 / 其他        | LABO 整包未加载或异常；看 D 节全 VRAM 探针命中 + 游戏截图 |
  D 节若在别的 VRAM 位置找到 0x22 实心块 → ID 是「目标槽号」，仍是开关（更有利）。

用法: python 94_块ID开关验证8g.py [输出目录]
判读: python 92_验证8f读取.py <存档.sav>
"""
import os
import shutil
import sys
import struct
import importlib.util as _u

BASE_DIR = '03_洛克人8/成品_逐场景字库验证8f'
BASE = BASE_DIR + '/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_块ID开关验证8g'

SEC, USER = 2352, 24
LAB_LBA = 164243                 # LABO.PAC 起始 LBA
HDR_OFF = 0x08 + 14 * 8         # 块14 的 id 字段在文件内偏移 = 0x78
OLD_ID, NEW_ID = 0x0101, 0x0105
BLK_SIZE = 0x18000


def rd_user(path, lba, nsec=1):
    with open(path, 'rb') as f:
        out = bytearray()
        for i in range(nsec):
            f.seek((lba + i) * SEC + USER)
            out += f.read(2048)
    return bytes(out)


def main():
    assert os.path.isfile(BASE), '缺 8f 基底: ' + BASE
    hdr = rd_user(BASE, LAB_LBA)
    cnt, total = struct.unpack_from('<II', hdr, 0)
    bid, bsz = struct.unpack_from('<II', hdr, HDR_OFF)
    print('基底 LABO 头: count=%d total=%#x' % (cnt, total))
    print('  块14 @%#x  id=%#06x size=%#x' % (HDR_OFF, bid, bsz))
    assert (cnt, total) == (17, 0x75800), 'LABO 头不符'
    assert (bid, bsz) == (OLD_ID, BLK_SIZE), '块14 不是预期的 0x0101/0x18000'
    # 字库探针仍在
    labfont = rd_user(BASE, LAB_LBA + 0x39800 // 2048, 0x7000 // 2048)
    assert labfont == bytes([0x22]) * 0x7000, '8f 的 LABO 字库探针不在，基底有误'

    os.makedirs(OUT_DIR, exist_ok=True)
    out_t1 = os.path.join(OUT_DIR, 'Rockman 8 (CN) (Track 1).bin')
    shutil.copyfile(BASE, out_t1)

    spec = _u.spec_from_file_location('ps1', '99_公共/工具/31_PS1扇区校验.py')
    ps1 = _u.module_from_spec(spec)
    spec.loader.exec_module(ps1)

    with open(out_t1, 'r+b') as f:
        f.seek(LAB_LBA * SEC + USER + HDR_OFF)
        f.write(struct.pack('<I', NEW_ID))
        f.seek(LAB_LBA * SEC)
        sb = bytearray(f.read(SEC))
        assert sb[15] == 2 and not (sb[18] & 0x20), 'LBA%d 非 Form1!' % LAB_LBA
        ps1.fix_sector(sb)
        f.seek(LAB_LBA * SEC)
        f.write(bytes(sb))

    # 回读终检
    got = rd_user(out_t1, LAB_LBA)
    nbid, nbsz = struct.unpack_from('<II', got, HDR_OFF)
    assert nbid == NEW_ID and nbsz == BLK_SIZE, '块14 改写失败'
    assert struct.unpack_from('<II', got, 0) == (17, 0x75800), 'count/total 被误改'
    assert rd_user(out_t1, LAB_LBA + 0x39800 // 2048, 14) == labfont, '字库探针被误改'
    with open(out_t1, 'rb') as f:
        f.seek(LAB_LBA * SEC)
        sb = f.read(SEC)
    chk = bytearray(sb)
    ps1.fix_sector(chk)
    assert bytes(chk) == sb, 'LBA%d EDC 终检不符' % LAB_LBA
    print('已改: 块14 id %#06x → %#06x；size/count/total/字库探针/文件长度全部不变 ✓'
          % (OLD_ID, NEW_ID))
    print('EDC/ECC 重算 1 扇区 (LBA %d)，终检通过 ✓' % LAB_LBA)

    for i in range(2, 5):
        name = 'Rockman 8 (CN) (Track %d).bin' % i
        shutil.copyfile(os.path.join(BASE_DIR, name), os.path.join(OUT_DIR, name))
    shutil.copyfile(os.path.join(BASE_DIR, 'Rockman 8 (CN).cue'),
                    os.path.join(OUT_DIR, 'Rockman 8 (CN).cue'))
    print('4 轨 + cue 齐全 → ' + OUT_DIR)


if __name__ == '__main__':
    main()
