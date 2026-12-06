#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""91_逐场景字库验证8f.py —— 零风险纯数据验证：LABO 字库副本到底生不生效

★ 背景（2026-11-06，8e 判读 + static8g/8h/8i 静态取证）

  8e 实测：LoadImage 从开机到对话页调用 15257 次，无过滤 + kseg1 记录。
    字库页槽 32 条全是动画播放器竖条 (x=0..240,y=0/240,24x240,src=0x80068000)，
    **没有任何一次 (0,32,0x40,0xE0) 字库上传** → LoadImage 通道判死。

  static8g Q1（决定性）：VRAM (x=0, y=32+r) 前 128B 与光盘 COMNCHAR.PAC
    @0x2b000 字库块第 r 行 **224/224 行逐字节完全一致**。
    → 字库就是这块光盘数据镜像，v7 改盘能显示汉字已实证。

  static8h（全盘核实）：字库副本只有 2 份
    · COMNCHAR.PAC @0x2b000（0x7000 B，100% 一致）
    · LABO.PAC      @0x39800（0x7000 B，100% 一致）
    · v7 成品里两份**都**被改写了 171 格，且逐字节相同。
  → 项目记忆里「LABO.PAC 无字库副本 → 逐场景独立字集不成立」这条否决项
    与实证冲突（当年找的是 0x40000，属误报；正确偏移是 0x39800）。

  这条矛盾值得一次零风险实测：
    如果游戏进研究所时**重新灌入 LABO 的字库副本**，那么就能按场景
    分配不同汉字集，600~800 汉字分摊到多个 PAC，完全绕开
    「VRAM 空闲区上传 + tpage 切页」这条久攻不下的路线。

★ 本版做法（纯静态数据改动，零运行时代码、零钩子、零显存写入、零 DMA）
  基底 = 成品_试验0v7（已汉化 STAGE00 剧情 + LABO 研究所）
  只把 **LABO.PAC 的字库块 14 个扇区**整块填成 0x22（4bpp 亮灰实心）：
    · COMNCHAR 字库保持 v7 中文 171 格不变
    · LABO 字库所有 224 格 → 实心亮灰方块（肉眼极醒目）
    · 其余文件、exe、文本、指针一律不动
    · 重算 14 扇区 EDC/ECC

★ 判读（92 号读取器，离线比对存档 VRAM）
  · 研究所对话存档 VRAM (0,32) 字库区 = 0x22 实心 → ★ LABO 副本生效
    → 逐场景字库切换成立 → 转「按 PAC 分配汉字集」生产路线
  · 字库区仍是 v7 中文 → LABO 副本是打包冗余/只在特定时机用
    → 逐场景不成立，回静态扩容路线（继续攻上传链）

  用户肉眼辅助：进研究所对话时若**文字全变成灰色方块**= LABO 生效；
  若文字仍是正常中文 = 未生效。开场剧情（COMNCHAR）应始终正常。

★ 扇区定位（已实证 v7 两份字库逐字节相同，定位无误）
  COMNCHAR.PAC LBA=163764 + 0x2b000/2048=86 → 163850，14 扇区
  LABO.PAC      LBA=164243 + 0x39800/2048=115 → 164358，14 扇区

用法: python 91_逐场景字库验证8f.py [输出目录]
判读: python 92_验证8f读取.py <存档.sav>
"""
import os
import shutil
import sys
import struct
import importlib.util as _u

BASE_DIR = '03_洛克人8/成品_试验0v7'
BASE = BASE_DIR + '/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_逐场景字库验证8f'

SEC, USER = 2352, 24
COM_FONT_LBA = 163764 + 0x2b000 // 2048      # 163850
LAB_FONT_LBA = 164243 + 0x39800 // 2048      # 164358
NFONT_SEC = 0x7000 // 2048                   # 14
PROBE = 0x22                                 # 4bpp: 两个 nib 都是 2 = 亮灰实心


def rd_user(path, lba, nsec):
    with open(path, 'rb') as f:
        out = bytearray()
        for i in range(nsec):
            f.seek((lba + i) * SEC + USER)
            out += f.read(2048)
    return bytes(out)


def main():
    assert os.path.isfile(BASE), '缺 v7 基底: ' + BASE
    com = rd_user(BASE, COM_FONT_LBA, NFONT_SEC)
    lab = rd_user(BASE, LAB_FONT_LBA, NFONT_SEC)
    assert len(com) == len(lab) == 0x7000
    assert com == lab, 'v7 两份字库本应逐字节相同，定位可能有误'
    print('基底校验：COMNCHAR/LABO 字库各 %#xB，逐字节相同 ✓' % len(com))
    print('  改前 LABO 非零字节 = %d' % sum(1 for x in lab if x))

    os.makedirs(OUT_DIR, exist_ok=True)
    out_t1 = os.path.join(OUT_DIR, 'Rockman 8 (CN) (Track 1).bin')
    shutil.copyfile(BASE, out_t1)

    # 载入扇区校验模块
    spec = _u.spec_from_file_location('ps1', '99_公共/工具/31_PS1扇区校验.py')
    ps1 = _u.module_from_spec(spec)
    spec.loader.exec_module(ps1)

    probe_block = bytes([PROBE]) * 0x7000
    secset = []
    with open(out_t1, 'r+b') as f:
        for i in range(NFONT_SEC):
            s = LAB_FONT_LBA + i
            f.seek(s * SEC + USER)
            f.write(probe_block[i * 2048:(i + 1) * 2048])
            secset.append(s)
        for s in secset:
            f.seek(s * SEC)
            sb = bytearray(f.read(SEC))
            assert sb[15] == 2 and not (sb[18] & 0x20), 'LBA%d 非 Form1!' % s
            ps1.fix_sector(sb)
            f.seek(s * SEC)
            f.write(bytes(sb))
    print('已把 LABO 字库 %d 扇区 (LBA %d..%d) 填成 0x%02x 实心，EDC/ECC 重算 %d 扇区'
          % (NFONT_SEC, LAB_FONT_LBA, LAB_FONT_LBA + NFONT_SEC - 1, PROBE, len(secset)))

    # 回读 + EDC 终检
    got = rd_user(out_t1, LAB_FONT_LBA, NFONT_SEC)
    assert got == probe_block, 'LABO 字库回读不符'
    assert rd_user(out_t1, COM_FONT_LBA, NFONT_SEC) == com, 'COMNCHAR 字库被误改'
    with open(out_t1, 'rb') as f:
        for s in secset:
            f.seek(s * SEC)
            sb = f.read(SEC)
            chk = bytearray(sb)
            ps1.fix_sector(chk)
            assert bytes(chk) == sb, 'LBA%d EDC 终检不符' % s
    print('回读校验 + EDC 终检通过；COMNCHAR 保持 v7 中文未动 ✓')

    # 其余 3 轨 + cue 直接复用 v7
    for i in range(2, 5):
        name = 'Rockman 8 (CN) (Track %d).bin' % i
        shutil.copyfile(os.path.join(BASE_DIR, name), os.path.join(OUT_DIR, name))
    cue_src = os.path.join(BASE_DIR, 'Rockman 8 (CN).cue')
    assert os.path.isfile(cue_src), '缺 v7 cue'
    shutil.copyfile(cue_src, os.path.join(OUT_DIR, 'Rockman 8 (CN).cue'))
    print('4 轨 + cue 齐全 → ' + OUT_DIR)


if __name__ == '__main__':
    main()
