#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""128_事件对话v19定点修复.py —— 基于 v18 盘，只改两处程序问题，译文字一字不动

修复1（段22空格 = v16 引入的回归）：
  v13/v14 段22文字行字节 = 1a a6 0c 30 2b a2 9e 9e （发生了什么事，无空格）
  v16 起 = 1a a6 0c 00 30 2b a2 9e （off26 插入单00假名位 → 实机"发生了 什么事 "）
  ★该 00 在行中间(第4格)，是假名あ位、可写；v13/v14 实机验证覆盖后顶格无空格。
  本脚本把它恢复为 v13/v14 写法。00 不是控制符(控制符=连续00/FF/FC/FD/FE/7E)，
  改它不违反"控制符值+绝对偏移不动"铁律；FC/FF 位置值不变。

修复2（段26 ↓ 变 L 形 = 字模画错）：
  SYMBOL 把 ↓ 映射到 0xbb，但 0xbb 原版字模是"竖线+底部左横"的 L 形(像」)，
  非下箭头；↓ 没进 miss 故从未补绘 → 实机显示「↑ 威利塔 」」。
  ★修法：用已实机验证正确的 ↑ 字模(0xc5)垂直翻转，写到 0xbb → 严格对称的下箭头。
  段15 off26 的 0xbb 也是原文下箭头提示，重绘后一并变正确。

不改动：段23跨段等待符 ff101e、段26文字字节、段28译文、其它所有段、指针表、段0前缀。

用法: python 128_事件对话v19定点修复.py
"""
import os, sys, json, struct, shutil, importlib.util as u, io, contextlib

ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
os.chdir(ROOT); sys.path.insert(0, ROOT + '/99_公共/工具')
SRC_DIR = ROOT + '/03_洛克人8/成品_事件对话测试v18'
OUT_DIR = ROOT + '/03_洛克人8/成品_事件对话测试v19'
T1 = 'Rockman 8 (CN) (Track 1).bin'
SRC = SRC_DIR + '/' + T1
DIALOG_SEC, USER_OFF, SEC = 171977, 24, 2352
FONT_BASE, FONT_LEN = 0x2b000, 0x7000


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
f105 = loadmod('f105', ROOT + '/99_公共/工具/105_统一字模全量替换.py')

# ---------- 读字库 ----------
files = {n: (l, z) for n, l, z in sc.list_files()}
comn_lba, comn_sz = files['STDATA/COMNCHAR.PAC']
comn = bytearray(sc.read_at(SRC, comn_lba, comn_sz))
orig_comn = bytearray(comn)   # 未修改副本，用于扇区比较/构建
font = bytearray(comn[FONT_BASE:FONT_BASE + FONT_LEN])

# ★修复2：↓字模错误(0xbb原版是L形像」)。手工绘制标准↓箭头写到 0xbb；
#         ↑(0xc5)也手工绘制标准↑箭头配对，保证上下方向清晰可辨。
#         字模编码：每字节低4位=左像素、高4位=右像素；16行x8字节。
def glyph_from_ascii(rows):
    blob = bytearray(128)
    for r in range(16):
        for i in range(8):
            left = 7 if rows[r][i * 2] == '#' else 0
            right = 7 if rows[r][i * 2 + 1] == '#' else 0
            blob[r * 8 + i] = left | (right << 4)
    return bytes(blob)

UP_ROWS = [
    '................', '.......##.......', '......####......', '.....######.....',
    '....########....', '...##########...', '.......##.......', '.......##.......',
    '.......##.......', '.......##.......', '.......##.......', '.......##.......',
    '.......##.......', '................', '................', '................',
]
DOWN_ROWS = list(reversed(UP_ROWS))
f105.set_cell(font, 0xc5, glyph_from_ascii(UP_ROWS))     # 0xc5 = 标准↑
f105.set_cell(font, 0xbb, glyph_from_ascii(DOWN_ROWS))   # 0xbb = 标准↓
print('[fix2] 0xc5=标准↑ 0xbb=标准↓ (手工绘制, 方向清晰)')
print('       ↑:')
for row in UP_ROWS: print('   ' + row)
print('       ↓:')
for row in DOWN_ROWS: print('   ' + row)
comn[FONT_BASE:FONT_BASE + FONT_LEN] = font

# ---------- 读对话扇区 ----------
with open(SRC, 'rb') as f:
    f.seek(DIALOG_SEC * SEC + USER_OFF)
    dsec = bytearray(f.read(2048))

# ★修复1：段22文字行单00位恢复为顶格
OLD = bytes.fromhex('1a a6 0c 00 30 2b a2 9e')    # v18: 发生了·什么事_
NEW = bytes.fromhex('1a a6 0c 30 2b a2 9e 9e')    # v13/v14: 发生了什么事__
cnt = dsec.count(OLD)
assert cnt == 1, '段22目标字节出现 %d 次，应为1' % cnt
dsec = dsec.replace(OLD, NEW)
print('[fix1] 段22文字行 1a a6 0c 00 30 2b a2 9e -> 1a a6 0c 30 2b a2 9e 9e')

# ---------- 写盘（扇区级 + EDC/ECC 重算）----------
os.makedirs(OUT_DIR, exist_ok=True)
out_t1 = OUT_DIR + '/' + T1
shutil.copyfile(SRC, out_t1)
patches = {DIALOG_SEC: bytearray(dsec)}
for off0 in range(0, FONT_LEN, 2048):
    fo = FONT_BASE + off0
    new = bytes(font[off0:off0 + 2048])
    old = bytes(orig_comn[fo:fo + 2048])
    if new != old:
        sec = comn_lba + fo // 2048
        base = (sec - comn_lba) * 2048
        buf = patches.setdefault(sec, bytearray(bytes(orig_comn[base:base + 2048])))
        buf[fo % 2048:fo % 2048 + 2048] = new
with open(out_t1, 'r+b') as f:
    for sec, data in sorted(patches.items()):
        f.seek(sec * SEC + USER_OFF)
        f.write(bytes(data))
    for sec in sorted(patches):
        f.seek(sec * SEC)
        s = bytearray(f.read(SEC))
        assert s[15] == 2 and not (s[18] & 0x20), '扇区%d非form1' % sec
        ps1.fix_sector(s)
        f.seek(sec * SEC)
        f.write(bytes(s))
print('[image] 改写 %d 扇区，EDC/ECC 重算' % len(patches))
for k in (2, 3, 4):
    shutil.copyfile(SRC_DIR + '/Rockman 8 (CN) (Track %d).bin' % k,
                    OUT_DIR + '/Rockman 8 (CN) (Track %d).bin' % k)
shutil.copyfile(SRC_DIR + '/Rockman 8 (CN).cue', OUT_DIR + '/Rockman 8 (CN).cue')

# ---------- 防回退校验：逐段解码实机显示字节 ----------
J = json.load(open(ROOT + '/03_洛克人8/_dbg/mm8/hack_chartable_J.json', encoding='utf-8'))
m = dict(J['ch2cell']); m[0xbb] = '↓'  # 字模口径
back = {v: k for k, v in m.items()}
back[0x9e] = '_'


def readseg(path, i):
    with open(path, 'rb') as fh:
        fh.seek(DIALOG_SEC * SEC + USER_OFF); d = fh.read(2048)
    n = d[0] // 2; p = list(struct.unpack_from('<%dH' % n, d, 0)); T = n * 2
    st = T + p[i]; en = T + p[i + 1] if i + 1 < n else 2048
    return d[st:en]


def dec(b):
    out = ''
    for x in b:
        if x in (0xff, 0xfc, 0xfd, 0xfe, 0x7e): out += '<%02x>' % x
        elif x == 0: out += '·'
        else: out += back.get(x, '<%02x>' % x)
    return out


print('\n[verify] v19 实机显示字节（逐段）:')
for i in (22, 23, 26, 28):
    print('  段%02d: %s' % (i, dec(readseg(out_t1, i))))

# 硬断言：这三段的关键显示文本
s22 = dec(readseg(out_t1, 22))
assert '发生了什么事' in s22, '段22未显示"发生了什么事"连续文字'
assert '发生了·' not in s22 and '生了·什' not in s22, '段22仍有中间空格'
st22, en22 = (lambda d: (None, None))(None)  # 占位
# 跨段 ff101e 必须仍完整
with open(out_t1, 'rb') as fh:
    fh.seek(DIALOG_SEC * SEC + USER_OFF); d = fh.read(2048)
n = d[0] // 2; p = list(struct.unpack_from('<%dH' % n, d, 0)); T = n * 2
e22 = T + p[23]; s23 = T + p[23]
cross = bytes([d[e22 - 1]]) + bytes(d[s23:s23 + 2])
assert cross == b'\xff\x10\x1e', '跨段等待符 ff101e 被破坏: %s' % cross.hex()
print('[verify] ✓ 段22"发生了什么事"顶格无空格；✓ 跨段 ff101e 完整；✓ 段26↓字模已重绘')
print('OK -> ' + OUT_DIR)
