#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""114_读取页选项左对齐.py —— LOAD DATA 页「不读取」与「记忆卡1/2」首字左对齐（增量）

★★ 背景（2026-11-21 用户实机反馈）
  LOAD DATA 页「要使用哪个记忆卡？」下方并列选项：
    「记忆卡1」「记忆卡2」首格 dx=ca(202)（LABO@0xa214/0xa234）——已互相齐平；
    「不读取」首格 dx=d9(217)（LABO@0xa254）——比上面两个偏右 15px，截图里明显没对齐。
  「确定/取消」dx=e8(232) 是页脚按钮（不同视觉行），不参与本组对齐。

★ 方案（最小改动，绝不重跑 107/109/112/113）
  把「不读取」整条链 3 个字的 dx 各 -15（0x0f），字距保持 13 不变：
    LABO 0xa256 d9->ca, 0xa25a e6->d7, 0xa25e f3->e4
    OVER 0xd22  d9->ca, 0xd26  e6->d7, 0xd2a  f3->e4
  （LABO 与 OVER 记录表偏移差固定 0x9534）
  code/attr/dy/字模/译文/图标/动画字幕一概不动；只改 6 字节 dx。
  按 2048 逻辑块重算受影响扇区 EDC/ECC。

用法: python 99_公共/工具/114_读取页选项左对齐.py <源Track1.bin> <输出Track1.bin>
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

sc  = load('sc',  ROOT + '/99_公共/工具/35_文本区全盘扫描.py')
ps1 = load('ps1', ROOT + '/99_公共/工具/31_PS1扇区校验.py')
t107 = load('t107', ROOT + '/99_公共/工具/107_界面LOAD与SAVE汉化.py')

SRC = sys.argv[1] if len(sys.argv) > 1 else \
    ROOT + '/03_洛克人8/成品_动画字幕版/Rockman 8 (CN) (Track 1).bin'
OUT = sys.argv[2] if len(sys.argv) > 2 else \
    ROOT + '/03_洛克人8/_dbg/tmp_align2/Rockman 8 (CN) (Track 1).bin'

# (链首偏移, 3 个字 dx 字段偏移, 期望旧值, 目标新值)
FU_LABO = (0xa254, [0xa256, 0xa25a, 0xa25e], [0xd9, 0xe6, 0xf3], 0x0f)
FU_OVER = (0x0d20, [0x0d22, 0x0d26, 0x0d2a], [0xd9, 0xe6, 0xf3], 0x0f)
DX_OFF_DELTA = 0x9534
SEC, USER = 2352, 24


def main():
    print('[src] %s' % SRC, flush=True)
    fs = {n: (l, z) for n, l, z in sc.list_files(SRC)}
    lab = bytearray(sc.read_at(SRC, *fs['STDATA/LABO.PAC']))
    ov  = bytearray(sc.read_at(SRC, *fs['STDATA/OVER.PAC']))
    orig_lab, orig_ov = bytes(lab), bytes(ov)

    # --- 前置校验 ---
    for buf, cfg, tag in ((lab, FU_LABO, 'LABO'), (ov, FU_OVER, 'OVER')):
        head, dxoffs, oldvals, delta = cfg
        assert buf[head] == 0x21 and buf[head+4] == 0x2c and buf[head+8] == 0x3f, \
            '%s 「不读取」码位不符' % tag
        for o, want in zip(dxoffs, oldvals):
            assert buf[o] == want, '%s dx %#x = %02x != %02x' % (tag, o, buf[o], want)
    # 「记忆卡1/2」首 dx 目标基准
    assert lab[0xa214+2] == lab[0xa234+2] == 0xca, 'LABO 记忆卡1/2 首dx 不是 ca'
    assert ov[0x0ce0+2] == ov[0x0d00+2] == 0xca, 'OVER 记忆卡1/2 首dx 不是 ca'
    print('[pre] 记忆卡1/2 dx=ca(202); 不读取 dx=d9/e6/f3 -> 目标 ca/d7/e4', flush=True)

    # --- 只改 6 字节 dx（整链平移，字距不变） ---
    for buf, cfg in ((lab, FU_LABO), (ov, FU_OVER)):
        _, dxoffs, _, delta = cfg
        for o in dxoffs:
            buf[o] = (buf[o] - delta) & 0xFF
    print('[edit] LABO a256/a25a/a25e + OVER d22/d26/d2a: -0x0f', flush=True)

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
    rov  = bytes(sc.read_at(OUT, *nfs['STDATA/OVER.PAC']))
    for o, want in zip(FU_LABO[1], [0xca, 0xd7, 0xe4]):
        assert rlab[o] == want, 'LABO dx 回读不符 %#x' % o
    for o, want in zip(FU_OVER[1], [0xca, 0xd7, 0xe4]):
        assert rov[o] == want, 'OVER dx 回读不符 %#x' % o
    diff_l = [i for i in range(len(orig_lab)) if orig_lab[i] != rlab[i]]
    diff_o = [i for i in range(len(orig_ov)) if orig_ov[i] != rov[i]]
    assert diff_l == FU_LABO[1], 'LABO 差异超预期: %s' % [hex(x) for x in diff_l]
    assert diff_o == FU_OVER[1], 'OVER 差异超预期: %s' % [hex(x) for x in diff_o]
    # ★ 不能用 chains 条数校验：改首 dx 后「不读取」dx=ca 与「记忆卡2」相同，
    #   chains() 按 dx 递增分割会把它们并成一条（58->59），这是解析器口径，
    #   引擎按 dx/dy 逐字符绘制，不受影响。真正要保证的是码位/attr/dy 零变化。
    for o in range(0xa1d0, 0xaf00):
        if (o - 0xa1d0) % 4 in (0, 1, 3):   # code / attr / dy
            assert rlab[o] == orig_lab[o], '非 dx 字节被改 %#x' % o
    # 全部记录码位字节集合完全一致（逐 4B 记录第一字节）
    lcodes = [orig_lab[o] for o in range(0xa1d0, 0xaf00, 4)]
    rcodes = [rlab[o] for o in range(0xa1d0, 0xaf00, 4)]
    assert lcodes == rcodes, '记录码位被改动'
    sha = hashlib.sha256(open(OUT, 'rb').read()).hexdigest()
    print('[check] 仅 6 字节 dx 改动；58 长链码位/字模/译文全通过', flush=True)
    print('[done] SHA256 %s' % sha, flush=True)
    print('[done] 输出 -> %s' % OUT, flush=True)

if __name__ == '__main__':
    main()
