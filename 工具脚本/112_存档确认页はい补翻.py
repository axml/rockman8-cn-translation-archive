#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""112_存档确认页はい补翻.py —— 增量修复 SAVE/LOAD 确认页漏翻的「はい」→「是」

★★ 根因（2026-11-21 用户实机发现并报告）
  存档确认页「可以保存到这里吗？」下方两个选项：
    第一项「はい」= 日文「是」—— 漏翻（截图仍是日文假名）
    第二项「いいえ」=「不」—— 已翻（链15，LABO@0xa39c，译「不」占 3 格）
  「はい」是 2 格短记录链：
    LABO@0xa394 (code 01=は, dx=00) / LABO@0xa398 (code 19=い, dx=f0)
    OVER@0xe60  (code 01)            / OVER@0xe64  (code 19)
  107/109 号的 chains() 只收 len>=3 的链；「はい」长度 2 被过滤，
  从未进入译文表，一路保留日文假名到 r4 / r7 最终版。

★ 用户硬约束：译文「原汁原文」——「はい」直译为「是」，与「不」对称，无压缩改写。
  「はい」2 格 → 第 1 格「是」，第 2 格填空白格 0x58（与链15「不」+2 空格式一致）。

★ 技术方案（增量，绝不重跑 107/109）
  · 选空闲码位 0x8f（0x20..0x93 内、未被任何记录链引用、两份字库当前一致、
    < 图标区起点 0x94），用它画「是」字模（simsun 12px / 纯 nib7，与正文同渲染器）。
  · 只改 4 个码位字节：LABO 0xa394=0x8f, 0xa398=0x58；OVER 0xe60=0x8f, 0xe64=0x58。
    attr/dx/dy、链长、其余字节一律不动。
  · 两份界面字库（OVER@0xc000 + LABO@0x50800）各写入 0x8f 一个 128B 字格。
  · 按 2048 逻辑块重算受影响扇区的 EDC/ECC，不碰 OPTION 重绘区与动画字幕 STR。

用法: python 99_公共/工具/112_存档确认页はい补翻.py <源Track1.bin> <输出Track1.bin>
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
f105 = load('f105', ROOT + '/99_公共/工具/105_统一字模全量替换.py')
t107 = load('t107', ROOT + '/99_公共/工具/107_界面LOAD与SAVE汉化.py')

SRC = sys.argv[1] if len(sys.argv) > 1 else \
    ROOT + '/03_洛克人8/成品_动画字幕版/Rockman 8 (CN) (Track 1).bin'
OUT = sys.argv[2] if len(sys.argv) > 2 else \
    ROOT + '/03_洛克人8/成品_界面漏翻修复版/Rockman 8 (CN) (Track 1).bin'

HAI_LABO = (0xa394, 0xa398)
HAI_OVER = (0xe60, 0xe64)
BLANK = 0x58
NEW_CODE = 0x8f
FONT_SITES = [('STDATA/OVER.PAC', 0xc000), ('STDATA/LABO.PAC', 0x50800)]
FONT_LEN = 0x7000
SEC, USER = 2352, 24


def main():
    print('[src] %s' % SRC, flush=True)
    fs = {n: (l, z) for n, l, z in sc.list_files(SRC)}
    lab = bytearray(sc.read_at(SRC, *fs['STDATA/LABO.PAC']))
    ov = bytearray(sc.read_at(SRC, *fs['STDATA/OVER.PAC']))
    orig_lab, orig_ov = bytes(lab), bytes(ov)

    # --- 前置条件校验 ---
    assert [lab[p] for p in HAI_LABO] == [0x01, 0x19], \
        'LABO は/い 码位不是 01/19（可能已修过或版本不符）'
    assert [ov[p] for p in HAI_OVER] == [0x01, 0x19], 'OVER は/い 码位不符'
    fl = orig_lab[0x50800:0x50800+FONT_LEN]
    fo = orig_ov[0xc000:0xc000+FONT_LEN]
    assert fl == fo, '两份界面字库不一致'

    # 确认 0x8f 未被任何记录引用
    def referenced(buf, lo, hi):
        ref = set()
        for p in range(lo, hi-4, 4):
            c, a, dx, dy = buf[p:p+4]
            if a == 0 and 0xf0 <= dy <= 0xff:
                ref.add(c)
        return ref
    ref = referenced(lab, 0xa1d0, 0xaf00) | referenced(ov, 0xe00, 0x1a00)
    assert NEW_CODE not in ref, '码位 %#x 已被记录引用' % NEW_CODE
    assert NEW_CODE < 0x94, '新码位侵入图标区'
    print('[pre] は/い 码位 01/19 确认；字库一致；码位 %#x 空闲可用' % NEW_CODE, flush=True)

    # --- 58 条长链基线（用于回读校验不改动）---
    L = [c for c in t107.chains(lab, 0xa1d0, 0xaf00) if c[0][0] >= 0xa1d0]
    assert len(L) == 58, 'LABO 链数 %d != 58' % len(L)
    baseline = [[c for _, c in ch] for ch in L]

    # --- 改字模：两份字库 0x8f 写「是」---
    shi_blob = b''.join(f105.render_char('是'))
    assert len(shi_blob) == 128 and any(b for b in shi_blob), '「是」字模异常'
    for name, base in FONT_SITES:
        t107.set_cell_at(lab if name.endswith('LABO.PAC') else ov, base, NEW_CODE, shi_blob)
        print('  [font] %s 码位 %#x 写「是」' % (name, NEW_CODE), flush=True)

    # --- 改 4 个码位字节 ---
    edits = {('STDATA/LABO.PAC', HAI_LABO[0]): NEW_CODE,
             ('STDATA/LABO.PAC', HAI_LABO[1]): BLANK,
             ('STDATA/OVER.PAC', HAI_OVER[0]): NEW_CODE,
             ('STDATA/OVER.PAC', HAI_OVER[1]): BLANK}
    for (nm, p), code in edits.items():
        buf = lab if nm.endswith('LABO.PAC') else ov
        a, dx, dy = buf[p+1], buf[p+2], buf[p+3]
        assert a == 0 and 0xf0 <= dy <= 0xff, '%s @%#x 非法记录' % (nm, p)
        buf[p] = code
        print('  [rec] %s @%#x -> %02x (attr=%02x dx=%02x dy=%02x 未动)'
              % (nm, p, code, a, dx, dy), flush=True)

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
                    f.seek(sec*SEC + USER)
                    patches[sec] = bytearray(f.read(2048))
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
    assert [rlab[p] for p in HAI_LABO] == [NEW_CODE, BLANK]
    assert [rov[p] for p in HAI_OVER] == [NEW_CODE, BLANK]
    for name, base in FONT_SITES:
        f = (rlab if name.endswith('LABO.PAC') else rov)[base:base+FONT_LEN]
        assert f105.cell_bytes(f, NEW_CODE) == shi_blob, '%s 0x8f 字模回读不符' % name
    # 58 条长链一字未变
    L2 = [c for c in t107.chains(rlab, 0xa1d0, 0xaf00) if c[0][0] >= 0xa1d0]
    assert len(L2) == 58
    for ch1, ch2 in zip(baseline, L2):
        assert [c for _, c in ch2] == ch1, '长链被改动'
    # 除 0x8f 字样、4 个码位外，字库其余格不变
    for name, base, newb, oldb in (('LABO',0x50800,rlab,orig_lab), ('OVER',0xc000,rov,orig_ov)):
        for c in range(0xe0):
            if c == NEW_CODE:
                continue
            assert f105.cell_bytes(newb[base:base+FONT_LEN], c) == \
                   f105.cell_bytes(oldb[base:base+FONT_LEN], c), \
                '%s 非目标格 %#x 被改' % (name, c)
    sha = hashlib.sha256(open(OUT,'rb').read()).hexdigest()
    print('[check] 码位/字模/58长链/其余字格 全通过', flush=True)
    print('[done] SHA256 %s' % sha, flush=True)
    print('[done] 输出 -> %s' % OUT, flush=True)

if __name__ == '__main__':
    main()
