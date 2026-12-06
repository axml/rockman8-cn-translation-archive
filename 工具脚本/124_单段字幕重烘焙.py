#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""124 号：★单段动画字幕重烘焙（只动指定 STR 段，其余 6 段原样保留）。

场景：用户只改了某一段的 SRT（如 mid3），不能整盘重烤——
      整盘重烤会用同样参数重编码其他 6 段，带来无谓画质损失，
      还可能覆盖用户已校准的 OP 时间轴。
      本工具从「动画字幕正式候选盘」复制整盘，先将该段区间还原为
      r4 原始无字幕扇区，再用 111 号 bake_one 只烤入新字幕。

关键：bake_one 内部从 r4 原始盘读 STR，故写回的新 STR 尾部残留
      也是 r4 无字幕数据，与其余 6 段口径一致；不会残留旧字幕帧。

用法:
  python 124_单段字幕重烘焙.py <新SRT路径> <输出目录> [tag=ROCK8_3] [基准盘目录]

★基准盘选择很关键：必须用「包含所有已修复内容」的盘做基准。
  若事件对话 v15 尚未合并进 r7，而你要烤字幕，则基准盘要填
  `★测试_对话v15语境润色`，否则会把已修好的 9 个扇区退回坏状态。
  省略时默认 r7 动画字幕候选盘。
"""
import importlib.util as u
import os
import shutil
import sys

ROOT = r'C:/Users/axmls/WorkBuddy/汉化'
TOOLS = ROOT + r'/99_公共/工具'
BASE_SUB = ROOT + r'/03_洛克人8/成品_动画字幕版'          # 动画字幕正式候选（r7）
BASE_RAW = ROOT + r'/03_洛克人8/成品_OPTION汉化版'        # r4 原始无字幕
SEC = 2352

# 复用 111 号的 bake_one / MOVIES / 扇区修复
sp = u.spec_from_file_location('b111', TOOLS + '/111_动画字幕烘焙.py')
b111 = u.module_from_spec(sp)
sp.loader.exec_module(b111)


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 1
    srt = sys.argv[1]
    outdir = sys.argv[2]
    tag = sys.argv[3] if len(sys.argv) > 3 else 'ROCK8_3'
    base_sub = sys.argv[4] if len(sys.argv) > 4 else BASE_SUB
    if tag not in b111.MOVIES:
        print('未知 tag:', tag)
        return 1
    lba, nsrc = b111.MOVIES[tag]
    os.makedirs(outdir, exist_ok=True)

    src_track = 'Rockman 8 (CN) (Track 1).bin'
    dst_bin = outdir + '/' + src_track
    shutil.copyfile(base_sub + '/' + src_track, dst_bin)
    print('[1/3] 已从动画字幕候选盘复制整盘', flush=True)

    # 把该段区间还原为 r4 原始无字幕扇区（清掉旧烘焙帧）
    with open(BASE_RAW + '/' + src_track, 'rb') as fr, open(dst_bin, 'r+b') as fw:
        fr.seek(lba * SEC)
        raw = fr.read(nsrc * SEC)
        fw.seek(lba * SEC)
        fw.write(raw)
    print('[2/3] %s 区间 LBA %d +%d 已还原为 r4 无字幕数据' %
          (tag, lba, nsrc), flush=True)

    # 只烤入新字幕
    if not b111.bake_one(tag, srt, dst_bin):
        print('!! 烘焙失败', flush=True)
        return 1

    # 其他轨道 + cue 硬链接
    for i in range(2, 5):
        s = base_sub + '/Rockman 8 (CN) (Track %d).bin' % i
        d = outdir + '/Rockman 8 (CN) (Track %d).bin' % i
        if os.path.exists(d):
            os.remove(d)
        try:
            os.link(s, d)
        except OSError:
            shutil.copyfile(s, d)
    shutil.copyfile(base_sub + '/Rockman 8 (CN).cue',
                    outdir + '/Rockman 8 (CN).cue')
    print('[3/3] done -> %s' % outdir, flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
