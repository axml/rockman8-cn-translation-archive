#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""111 号：★把中文字幕直接烘焙进 PS1 动画（ROM 内嵌，非外挂）。

★ 2026-11-14 实机验证通过：
  试验镜像 _r5_字幕试验 冷启动后，Capcom logo 动画下方出现清晰中文
  「洛克人8 中文版」，随后开场动画与 ROCKMAN 8 标题正常播放。
  证据 _dbg/r5_logo_12.png、_dbg/r5_logo_grid.png。

完整工具链：
  1. ffmpeg (psxstr demuxer + mdec 解码) 解出 STR 画面/声音
  2. ffmpeg (subtitles/libass) 把 SRT 中文字幕烧进画面
  3. psxavenc -t strcd -v v2 重新编码回 MDEC BS v2 + XA-ADPCM STR
  4. 按盘上绝对 LBA 重算 MSF / EDC / ECC，原位写回 Track1 副本
     （新 STR 必须 <= 原扇区数；实测 logo 999 < 1160，无需改目录表）

用法:
  python 111_动画字幕烘焙.py <任务.json> <输出目录>
任务 JSON 示例:
  [{"tag":"CAPCOM15","srt":"C:/.../logo.srt"},
   {"tag":"ROCK8_4","srt":"C:/.../end.srt"}]

依赖:
  _dbg/ffmpeg/ffmpeg.exe        (gyan.dev essentials 9.0.2)
  _dbg/psxavenc/psxavenc.exe    (WonderfulToolchain v0.3.0)
  31_PS1扇区校验.py
"""
import importlib.util as u
import json
import os
import shutil
import subprocess
import sys

ROOT = r'C:/Users/axmls/WorkBuddy/汉化'
DBG = ROOT + r'/03_洛克人8/_dbg'
TOOLS = ROOT + r'/99_公共/工具'
FF = ROOT + r'/_dbg/ffmpeg/ffmpeg.exe'
ENC = ROOT + r'/_dbg/psxavenc/psxavenc.exe'
BASE = ROOT + r'/03_洛克人8/成品_OPTION汉化版'
SRC = BASE + '/Rockman 8 (CN) (Track 1).bin'
SEC = 2352
WORK = DBG + r'/_subtitle_work'

# 名称 -> (起始 LBA, 扇区数)
# ★ 2026-11-14 重大修正：旧值全部错了约 12.5%（把 ISO data length
#   按 2352 B/扇区换算）。PS1 MODE2 光盘的 ISO9660 逻辑块是 2048 B，
#   目录表 data length = 物理扇区数 × 2048，故
#       正确扇区数 = data_length // 2048
#                   = 下一文件 extent LBA - 本文件 extent LBA
#   实证：ROCK8_0 extent 1734、ROCK8_1 extent 15049，
#         15049-1734 = 13315 扇区 = 88.77s（B 站 MV 89.07s）；
#         LBA 15048 带 0xc2 EOF 标志，1330 帧 / 88.66s。
#   旧值 11594 = 27269120/2352，只解出 1158 帧 / 77.20s，把动画腰斩。
#   7 段全部按同一规则修正，见 _dbg/check_op_tail.py 取证。
MOVIES = {
    'CAPCOM15': (574, 1160),
    'ROCK8_0': (1734, 13315),
    'ROCK8_1': (15049, 24727),
    'ROCK8_2': (39776, 19639),
    'ROCK8_3': (59415, 29613),
    'ROCK8_4': (89028, 36941),
    'ROCKBC': (125969, 32015),
}

STYLE = ("FontName=SimSun,FontSize=22,PrimaryColour=&H00FFFFFF,"
         "OutlineColour=&H00000000,BackColour=&H80000000,"
         "BorderStyle=3,Outline=1,Shadow=0,"
         "Alignment=2,MarginV=44")
# 说明：Alignment=2 底部居中，libass 多行字幕向上排，不会越出底边；
#       BorderStyle=3 + BackColour 半透明黑底框，保证明亮画面下也清晰；
#       MarginV=44 给两行留出安全边距。
# 早期 drawtext 实验用固定 y=h-38 画两行导致第二行被裁，已弃用。

sp = u.spec_from_file_location('ps1', TOOLS + '/31_PS1扇区校验.py')
ps1 = u.module_from_spec(sp)
sp.loader.exec_module(ps1)


def bcd(v):
    return ((v // 10) << 4) | (v % 10)


def set_msf(sec, lba):
    f = lba + 150
    sec[12] = bcd(f // 4500)
    sec[13] = bcd((f // 75) % 60)
    sec[14] = bcd(f % 75)
    sec[15] = 2


def fix(sec):
    if sec[18] & 0x20:                      # Form2 (音频扇区)
        edc = ps1.edc_compute(bytes(sec[16:2348]))
        sec[2348:2352] = edc.to_bytes(4, 'little')
    else:                                   # Form1 (视频扇区)
        ps1.fix_sector(sec)


def run(cmd, cwd=None):
    p = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE)
    if p.returncode:
        print('  !! 命令失败:', ' '.join(cmd[:4]),
              p.stderr.decode('utf-8', 'replace')[-500:], flush=True)
    return p.returncode == 0


def bake_one(tag, srt, dst_bin):
    # 空字幕段保留原盘不动，避免无谓的 MDEC 重编码损失画质
    txt = open(srt, encoding='utf-8-sig').read().strip()
    if not txt:
        print('  %s: 无字幕，保留原盘不动' % tag, flush=True)
        return True
    lba, nsrc = MOVIES[tag]
    os.makedirs(WORK, exist_ok=True)
    src_str = WORK + '/src.str'
    zh_mp4 = WORK + '/zh.mp4'
    zh_str = WORK + '/zh.str'
    # ASS 字幕自带样式（双语分行/分字号），不能用 force_style 覆盖
    is_ass = srt.lower().endswith('.ass')
    sub_name = 'sub.ass' if is_ass else 'sub.srt'
    srt_local = WORK + '/' + sub_name
    shutil.copyfile(srt, srt_local)

    with open(SRC, 'rb') as f:
        f.seek(lba * SEC)
        raw = f.read(nsrc * SEC)
    with open(src_str, 'wb') as f:
        f.write(raw)

    vf = ('subtitles=' + sub_name) if is_ass else \
         ("subtitles=sub.srt:force_style='%s'" % STYLE)
    # 音频走无损 PCM 直通：原盘 XA -> PCM WAV -> psxavenc 编码 XA，
    # 只经过一次有损转换；早期版本走 AAC 中转是两次有损，已弃用。
    if not run([FF, '-hide_banner', '-loglevel', 'error', '-y',
                '-i', 'src.str', '-vn', '-ar', '37800', '-ac', '2',
                '-c:a', 'pcm_s16le', 'src.wav'], cwd=WORK):
        return False
    if not run([FF, '-hide_banner', '-loglevel', 'error', '-y',
                '-i', 'src.str', '-vf', vf, '-an',
                '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '16',
                '-pix_fmt', 'yuv420p', 'zh_v.mp4'], cwd=WORK):
        return False
    if not run([FF, '-hide_banner', '-loglevel', 'error', '-y',
                '-i', 'zh_v.mp4', '-i', 'src.wav',
                '-map', '0:v:0', '-map', '1:a:0',
                '-c:v', 'copy', '-c:a', 'pcm_s16le', 'zh.mkv'], cwd=WORK):
        return False
    if not run([ENC, '-t', 'strcd', '-v', 'v2', '-f', '37800', '-b', '4',
                '-c', '2', '-F', '1', '-C', '1', '-s', '320x240',
                '-r', '15', '-x', '2', '-X', 'zh.mkv', 'zh.str'], cwd=WORK):
        return False

    new = open(zh_str, 'rb').read()
    nnew = len(new) // SEC
    print('  %s: 新 %d 扇区 / 原 %d 扇区' % (tag, nnew, nsrc), flush=True)
    if nnew > nsrc:
        print('  !! 新 STR 更大，无法原位替换。需降低 crf/分辨率或改目录表。',
              flush=True)
        return False
    with open(dst_bin, 'r+b') as f:
        for i in range(nnew):
            sec = bytearray(new[i * SEC:(i + 1) * SEC])
            set_msf(sec, lba + i)
            fix(sec)
            f.seek((lba + i) * SEC)
            f.write(bytes(sec))
    print('  已写入并重算 %d 扇区' % nnew, flush=True)
    return True


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 1
    tasks = json.load(open(sys.argv[1], encoding='utf-8'))
    outdir = sys.argv[2]
    os.makedirs(outdir, exist_ok=True)
    dst_bin = outdir + '/Rockman 8 (CN) (Track 1).bin'
    shutil.copyfile(SRC, dst_bin)

    for t in tasks:
        print('[%s] 烘焙中文字幕...' % t['tag'], flush=True)
        if not bake_one(t['tag'], t['srt'], dst_bin):
            print('!! %s 失败，中止' % t['tag'], flush=True)
            return 1

    for i in range(2, 5):
        s = BASE + '/Rockman 8 (CN) (Track %d).bin' % i
        d = outdir + '/Rockman 8 (CN) (Track %d).bin' % i
        if os.path.exists(d):
            os.remove(d)
        try:
            os.link(s, d)
        except OSError:
            shutil.copyfile(s, d)
    shutil.copyfile(BASE + '/Rockman 8 (CN).cue',
                    outdir + '/Rockman 8 (CN).cue')
    print('[done] -> %s' % outdir, flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
