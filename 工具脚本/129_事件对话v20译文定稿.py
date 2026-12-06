#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""129_事件对话v20译文定稿.py —— 基于 v19 盘，只改两处译文文字字节，其余零改动

用户 11-23 定稿：
  A) 段23「啊？他是谁？」→「咦，他是谁？」
     原 off9-14 = 4e c2 a7 35 a8 c2 (啊?他是谁?)
     改 off9-10 = 84(咦) bf(，)；off11-15 他是谁? 不动。6格对6字，字数不变。
     说话人保持原版(布鲁斯)——经字节证实段22/23本就同一说话人ff14 06, 不动任何控制符。
  B) 段28「きをつけていくよ」=叮嘱语「那你小心点吧」(用户定稿)
     原 off88-95 = 22 6f 27 d2 03 d3 32 d4 (我过去时会小心点)
     改 off88-93 = 48 10 d3 32 d4 2d (那你小心点吧) + off94-95 = 9e 9e 行尾留白
     原 off107-110 = 01 bf 46 46 (的，谢谢)
     改 off107-108 = 46 46 (谢谢顶格) + off109-110 = 9e 9e 行尾留白
     「的」字随叮嘱语不再需要。

严格不动：所有 FC/FF/FD/FE/7E/00等待/跨段ff101e、段长、指针表、字库、其它段。
每处改动均先断言原字节唯一匹配，改完全盘 diff 只允许下述 12 字节变化。

用法: python 129_事件对话v20译文定稿.py
"""
import os, sys, json, struct, shutil, importlib.util as u, io, contextlib

ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
os.chdir(ROOT); sys.path.insert(0, ROOT + '/99_公共/工具')
SRC_DIR = ROOT + '/03_洛克人8/成品_事件对话测试v19'
OUT_DIR = ROOT + '/03_洛克人8/成品_事件对话测试v20'
T1 = 'Rockman 8 (CN) (Track 1).bin'
SRC = SRC_DIR + '/' + T1
DIALOG_SEC, USER_OFF, SEC = 171977, 24, 2352


def loadmod(name, path, quiet=False):
    sp = u.spec_from_file_location(name, path)
    m = u.module_from_spec(sp)
    if quiet:
        with contextlib.redirect_stdout(io.StringIO()):
            sp.loader.exec_module(m)
    else:
        sp.loader.exec_module(m)
    return m


sc = loadmod('sc', ROOT + '/99_公共/工具/35_文本区全盘扫描.py')
ps1 = loadmod('ps1', ROOT + '/99_公共/工具/31_PS1扇区校验.py')

# ---------- 读对话扇区 ----------
with open(SRC, 'rb') as f:
    f.seek(DIALOG_SEC * SEC + USER_OFF)
    orig_dsec = bytearray(f.read(2048))
dsec = bytearray(orig_dsec)

# 段23: 啊？ -> 咦，
OLD23 = bytes.fromhex('4e c2 a7 35 a8 c2')   # 啊?他是谁?
NEW23 = bytes.fromhex('84 bf a7 35 a8 c2')   # 咦，他是谁?
assert dsec.count(OLD23) == 1, '段23目标 %s 出现%d次' % (OLD23.hex(), dsec.count(OLD23))
p23 = dsec.index(OLD23)
dsec[p23:p23+6] = NEW23
print('[A] 段23 off%d: %s -> %s  (啊? -> 咦，)' % (p23, OLD23.hex(), NEW23.hex()))

# 段28行1: 我过去时会小心点 -> 那你小心点吧__
OLD28a = bytes.fromhex('22 6f 27 d2 03 d3 32 d4')  # 我过去时会小心点
NEW28a = bytes.fromhex('48 10 d3 32 d4 2d 9e 9e')  # 那你小心点吧__
assert dsec.count(OLD28a) == 1, '段28行1目标出现%d次' % dsec.count(OLD28a)
p28a = dsec.index(OLD28a)
dsec[p28a:p28a+8] = NEW28a
print('[B1] 段28 off%d: %s -> %s  (我过去时会小心点 -> 那你小心点吧__)' % (p28a, OLD28a.hex(), NEW28a.hex()))

# 段28行2: 的，谢谢 -> 谢谢__
OLD28b = bytes.fromhex('01 bf 46 46')  # 的，谢谢
NEW28b = bytes.fromhex('46 46 9e 9e')  # 谢谢__
assert dsec.count(OLD28b) == 1, '段28行2目标出现%d次' % dsec.count(OLD28b)
p28b = dsec.index(OLD28b)
dsec[p28b:p28b+4] = NEW28b
print('[B2] 段28 off%d: %s -> %s  (的，谢谢 -> 谢谢__)' % (p28b, OLD28b.hex(), NEW28b.hex()))

# ---------- 全扇区 diff 只允许这 14 字节变化 ----------
diff = [(i, orig_dsec[i], dsec[i]) for i in range(2048) if orig_dsec[i] != dsec[i]]
assert len(diff) == 14, '对话扇区差异 %d 字节，应为14: %s' % (len(diff), diff)
print('[diff] 对话扇区差异 %d 字节(应为14: 段23改2 + 段28改8+4)' % len(diff))

# ---------- 写盘 ----------
os.makedirs(OUT_DIR, exist_ok=True)
out_t1 = OUT_DIR + '/' + T1
shutil.copyfile(SRC, out_t1)
with open(out_t1, 'r+b') as f:
    f.seek(DIALOG_SEC * SEC + USER_OFF)
    f.write(bytes(dsec))
    f.seek(DIALOG_SEC * SEC)
    s = bytearray(f.read(SEC))
    assert s[15] == 2 and not (s[18] & 0x20), '扇区非form1'
    ps1.fix_sector(s)
    f.seek(DIALOG_SEC * SEC)
    f.write(bytes(s))
print('[image] 仅改写对话扇区 %d，EDC/ECC 重算' % DIALOG_SEC)
for k in (2, 3, 4):
    shutil.copyfile(SRC_DIR + '/Rockman 8 (CN) (Track %d).bin' % k,
                    OUT_DIR + '/Rockman 8 (CN) (Track %d).bin' % k)
shutil.copyfile(SRC_DIR + '/Rockman 8 (CN).cue', OUT_DIR + '/Rockman 8 (CN).cue')

# ---------- 校验 ----------
J = json.load(open(ROOT + '/03_洛克人8/_dbg/mm8/hack_chartable_J.json', encoding='utf-8'))
m = dict(J['ch2cell']); m[0xbb] = '↓'
back = {v: k for k, v in m.items()}; back[0x9e] = '_'

with open(out_t1, 'rb') as fh:
    fh.seek(DIALOG_SEC * SEC + USER_OFF); rd = fh.read(2048)
n = rd[0] // 2; p = list(struct.unpack_from('<%dH' % n, rd, 0)); T = n * 2


def dec(i):
    st = T + p[i]; en = T + p[i+1] if i+1 < n else 2048
    out = ''
    for x in rd[st:en]:
        if x in (0xff, 0xfc, 0xfd, 0xfe, 0x7e): out += '<%02x>' % x
        elif x == 0: out += '·'
        else: out += back.get(x, '<%02x>' % x)
    return out


print('\n[verify] v20 实机显示字节:')
for i in (22, 23, 26, 28):
    print('  段%02d: %s' % (i, dec(i)))

s23 = dec(23); s28 = dec(28)
assert '咦，他是谁' in s23, '段23未显示"咦，他是谁": %s' % s23
assert '啊' not in s23, '段23仍有"啊"'
assert '那你小心点吧' in s28, '段28未显示"那你小心点吧": %s' % s28
assert '谢谢' in s28, '段28未显示"谢谢"'
# 跨段 ff101e
e22 = T + p[23]; s23o = T + p[23]
cross = bytes([rd[e22-1]]) + bytes(rd[s23o:s23o+2])
assert cross == b'\xff\x10\x1e', '跨段等待符破坏: %s' % cross.hex()
print('[verify] ✓段23"咦，他是谁" ✓段28"那你小心点吧/谢谢" ✓跨段ff101e完整 ✓控制符零改动')

# 字库扇区必须与原盘完全一致(本轮不动字库)
files = {nm: (l, z) for nm, l, z in sc.list_files()}
clba, csz = files['STDATA/COMNCHAR.PAC']
with open(out_t1, 'rb') as fa, open(SRC, 'rb') as fb:
    fa.seek(clba * SEC); na = fa.read(csz)
    fb.seek(clba * SEC); nb = fb.read(csz)
assert na == nb, '字库扇区被改动!'
print('[verify] ✓字库扇区与原盘逐字节一致')
print('OK -> ' + OUT_DIR)
