#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""113_存档选项左对齐.py —— 存档确认页「是」与「不」首字左对齐（增量）

★★ 背景（2026-11-21 用户要求左对齐）
  存档确认页「可以保存 到这里吗？」下方两个上下选项：
    「是」= 本次补翻的码位 0x8f，首格 LABO@0xa394 / OVER@0xe60
    「不」= 链15 译字，首格 LABO@0xa39c / OVER@0xe68
  原版「はい」首格 dx=00（8 位回绕，展开=256），「いいえ」首格 dx=ea(234)。
  两者相差 22px，「是」偏右 → 截图里两选项没首字对齐。
  其余并列选项组（记忆卡1/2=ca、数据1/2/3=e0、确定/取消=e8）首 dx 本就相同，已对齐，
  无需改动；左侧「记忆卡1/数据1/数据1」是层级展示非并列选项，保持原样。

★ 方案（最小改动，绝不重跑 107/109/112）
  只改「是」首格的 dx 字段 1 字节：00 -> ea（与「不」首格相同），
  LABO 0xa396 与 OVER 0xe62 各 1 字节。attr/dy/码位/链长/字模全部不动。
  「是」第二格空白 dx=f0 保持不动（不可见）。
  按 2048 逻辑块重算受影响扇区 EDC/ECC，不碰 OPTION 与动画字幕 STR。

用法: python 99_公共/工具/113_存档选项左对齐.py <源Track1.bin> <输出Track1.bin>
"""
import hashlib
import importlib.util as u
import os
import shutil
import sys

ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
os.chdir(ROOT)

def load(name, path):
    sp = u.spec_from_file_location(name, path)
    m = u.module_from_spec(sp); sp.loader.exec_module(m)
    return m

sc = load('sc', ROOT + '/99_公共/工具/35_文本区全盘扫描.py')
ps1 = load('ps1', ROOT + '/99_公共/工具/31_PS1扇区校验.py')
t107 = load('t107', ROOT + '/99_公共/工具/107_界面LOAD与SAVE汉化.py')

SRC = sys.argv[1] if len(sys.argv) > 1 else \
    ROOT + '/03_洛克人8/成品_动画字幕版/Rockman 8 (CN) (Track 1).bin'
OUT = sys.argv[2] if len(sys.argv) > 2 else \
    ROOT + '/03_洛克人8/_dbg/tmp_align/Rockman 8 (CN) (Track 1).bin'

# (首格code偏移, dx字段偏移, 期望当前dx, 目标dx)
SHI_LABO = (0xa394, 0xa396, 0x00, 0xea)
SHI_OVER = (0xe60,  0xe62,  0x00, 0xea)
FU_LABO_DX_OFF = 0xa39e   # 「不」首格 dx 字段，目标值应与之相同
FU_OVER_DX_OFF = 0xe6a
SEC, USER = 2352, 24


def main():
    print('[src] %s' % SRC, flush=True)
    fs = {n: (l, z) for n, l, z in sc.list_files(SRC)}
    lab = bytearray(sc.read_at(SRC, *fs['STDATA/LABO.PAC']))
    ov = bytearray(sc.read_at(SRC, *fs['STDATA/OVER.PAC']))
    orig_lab, orig_ov = bytes(lab), bytes(ov)

    # --- 前置校验 ---
    assert lab[SHI_LABO[0]] == 0x8f, 'LABO 首格不是「是」0x8f'
    assert ov[SHI_OVER[0]] == 0x8f, 'OVER 首格不是「是」0x8f'
    assert lab[FU_LABO_DX_OFF - 2] == 0x21, 'LABO「不」码位不符'
    assert ov[FU_OVER_DX_OFF - 2] == 0x21, 'OVER「不」码位不符'
    target = lab[FU_LABO_DX_OFF]
    assert target == ov[FU_OVER_DX_OFF] == 0xea, '「不」首格 dx 不是 ea'
    assert lab[SHI_LABO[1]] == SHI_LABO[2], 'LABO「是」dx 不是预期 00'
    assert ov[SHI_OVER[1]] == SHI_OVER[2], 'OVER「是」dx 不是预期 00'
    print('[pre] 「是」dx=00, 「不」dx=ea(234) 确认；目标=对齐到 ea', flush=True)

    # 58 条长链基线（回读校验用，本改动不应触及它们）
    L = [c for c in t107.chains(lab, 0xa1d0, 0xaf00) if c[0][0] >= 0xa1d0]
    assert len(L) == 58, 'LABO 链数 %d != 58' % len(L)
    baseline = [[c for _, c in ch] for ch in L]

    # --- 只改 2 字节 dx ---
    lab[SHI_LABO[1]] = SHI_LABO[3]
    ov[SHI_OVER[1]] = SHI_OVER[3]
    print('[edit] LABO 0xa396: 00 -> ea ; OVER 0xe62: 00 -> ea', flush=True)

    # --- 写盘：只改差异扇区 + EDC/ECC ---
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    shutil.copyfile(SRC, OUT)
    patches = {}
    for name in ('STDATA/OVER.PAC', 'STDATA/LABO.PAC'):
        new = bytes(ov if name.endswith('OVER.PAC') else lab)
        old = orig_ov if name.endswith('OVER.PAC') else orig_lab
        lba = fs[name][0]
        for i in range(0, len(new), 2048):
            chunk, was = new[i:i+2048], old[i:i+2048]
            if chunk == was:
                continue
            sec, off = lba + i//2048, i % 2048
            if sec not in patches:
                with open(SRC, 'rb') as f:
                    f.seek(sec*SEC + USER); patches[sec] = bytearray(f.read(2048))
            patches[sec][off:off+len(chunk)] = chunk
    with open(OUT, 'r+b') as f:
        for sec, data in sorted(patches.items()):
            f.seek(sec*SEC + USER); f.write(bytes(data))
        for sec in sorted(patches):
            f.seek(sec*SEC)
            s = bytearray(f.read(SEC))
            assert s[15] == 2 and not (s[18] & 0x20), '扇区 %d 非 form1' % sec
            ps1.fix_sector(s)
            f.seek(sec*SEC); f.write(bytes(s))
    print('[image] 改写 %d 扇区，EDC/ECC 重算' % len(patches), flush=True)

    # --- 回读校验 ---
    nfs = {n: (l, z) for n, l, z in sc.list_files(OUT)}
    rlab = bytes(sc.read_at(OUT, *nfs['STDATA/LABO.PAC']))
    rov = bytes(sc.read_at(OUT, *nfs['STDATA/OVER.PAC']))
    assert rlab[SHI_LABO[1]] == 0xea and rov[SHI_OVER[1]] == 0xea, 'dx 回读不符'
    assert rlab[SHI_LABO[0]] == 0x8f and rov[SHI_OVER[0]] == 0x8f, '码位被改'
    # 除这 2 字节外，两份 PAC 逐字节一致
    diff_l = [i for i in range(len(orig_lab)) if orig_lab[i] != rlab[i]]
    diff_o = [i for i in range(len(orig_ov)) if orig_ov[i] != rov[i]]
    assert diff_l == [0xa396], 'LABO 差异不止 dx: %s' % [hex(x) for x in diff_l]
    assert diff_o == [0xe62], 'OVER 差异不止 dx: %s' % [hex(x) for x in diff_o]
    L2 = [c for c in t107.chains(rlab, 0xa1d0, 0xaf00) if c[0][0] >= 0xa1d0]
    assert len(L2) == 58
    for ch1, ch2 in zip(baseline, L2):
        assert [c for _, c in ch2] == ch1, '长链被改动'
    sha = hashlib.sha256(open(OUT, 'rb').read()).hexdigest()
    print('[check] 仅 2 字节 dx 改动；58 长链/字模/码位全通过', flush=True)
    print('[done] SHA256 %s' % sha, flush=True)
    print('[done] 输出 -> %s' % OUT, flush=True)

if __name__ == '__main__':
    main()
