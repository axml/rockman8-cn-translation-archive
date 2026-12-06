#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""116_关卡事件对话_序幕式无填充重排.py —— 像序幕正文一样汉化事件对话

★★ 2026-11-21 用户质疑：「序幕汉化没有必须填充空格的问题，控制符不能调整位置吗？」
   核对 41/97 号工具证实：序幕正文 emit_block 译文长度可变、rebuild_region 重排指针表，
   控制符只校验字节序列一致（so==sn），绝对位置随文本缩短自然前移——且实机正常。
   事件对话表(扇区171977)与序幕正文表结构【完全同构】(表长+相对偏移的16位指针表)。
   故 v1~v5「每个 run 等长、控制符绝对位置不动、指针表零改动」是对 v1 失败的错误归因，
   从未严格验证。本脚本改用序幕同款方案：译文原长编码、零填充、重排指针表。

   改动仅三处(相对115)：
     ① 文本 run 直接 encode(译文)，不加任何 pad 空格
     ② 控制符/FF/TERM/ZERO 保持相对顺序，绝对位置随文本缩短前移
     ③ 指针表按新段长重算 ptr[i]=表长+sum(len(body[j]),j<i)；扇区尾部补0

   译文(stage5_translation.py)一字不改；补绘字库逻辑与 115 一致。
"""
import os, sys, json, struct, shutil, importlib.util as u
ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
os.chdir(ROOT); sys.path.insert(0, '99_公共/工具')

OUT_DIR = os.environ.get('MM8_OUT', ROOT + '/03_洛克人8/成品_事件对话测试v6')
SRC_DIR = os.environ.get('MM8_SRC', ROOT + '/03_洛克人8/成品_动画字幕版')
T1 = 'Rockman 8 (CN) (Track 1).bin'; SRC = SRC_DIR + '/' + T1
DIALOG_SEC = 171977; USER_OFF = 24
FONT_BASE = 0x2b000; FONT_LEN = 0x7000; SEC = 2352

def loadmod(name, path):
    sp = u.spec_from_file_location(name, path)
    m = u.module_from_spec(sp); sp.loader.exec_module(m); return m

sc = loadmod('sc', ROOT + '/99_公共/工具/35_文本区全盘扫描.py')
ps1 = loadmod('ps1', ROOT + '/99_公共/工具/31_PS1扇区校验.py')
font105 = loadmod('font105', ROOT + '/99_公共/工具/105_统一字模全量替换.py')
split = loadmod('split', ROOT + '/03_洛克人8/_dbg/split_dialogue.py')
TR = loadmod('tr', ROOT + '/03_洛克人8/_dbg/stage5_translation.py')
TRANS = TR.TRANS

# ---------- 1. 构造码表 mapC（与115一致） ----------
A = json.load(open(ROOT + '/03_洛克人8/_dbg/mm8/hack_chartable_A.json', encoding='utf-8'))['ch2cell']
mapC = dict(A)
SYMBOL = {'·': 0xbc, '（': 0xc7, '）': 0xc8, '↓': 0xbb, '↑': None}
for ch, code in SYMBOL.items():
    if code is not None and ch not in mapC:
        mapC[ch] = code
miss = []
for (idx, off), txt in TRANS.items():
    for ch in txt:
        if ch not in mapC and ch not in miss:
            miss.append(ch)
miss.append('↑'); miss = list(dict.fromkeys(miss))

CONTROL = {0x00, 0x7e, 0xfc, 0xfd, 0xfe, 0xff}
with open(SRC, 'rb') as _f:
    _f.seek(DIALOG_SEC * SEC + USER_OFF); _dsec0 = _f.read(2048)
_nptr0 = _dsec0[0] // 2
_pts0 = list(struct.unpack_from('<%dH' % _nptr0, _dsec0, 0)); _T0 = _nptr0 * 2
dialogue_used = set()
for _i in range(_nptr0):
    _st = _T0 + _pts0[_i]
    _en = _T0 + _pts0[_i + 1] if _i + 1 < _nptr0 else _st
    if _en > _st: dialogue_used.update(_dsec0[_st:_en])
used = set(mapC.values()) | CONTROL | dialogue_used
free_cells = sorted(c for c in range(0x74, 0xe0) if c not in used)
assert len(free_cells) >= len(miss), '空闲格不足: 需%d 有%d' % (len(miss), len(free_cells))
for ch, cell in zip(miss, free_cells[:len(miss)]):
    mapC[ch] = cell
print('[mapC] mapA %d + 补绘 %d；补绘: %s' % (
    len(A), len(miss), ' '.join('%s@%02x' % (ch, mapC[ch]) for ch in miss)))

cache = {ch: b''.join(font105.render_char(ch)) for ch in miss}

def encode(txt):
    out = bytearray()
    for ch in txt:
        if ch not in mapC: raise SystemExit('mapC 缺字符 %r' % ch)
        out.append(mapC[ch])
    return bytes(out)

# ---------- 2. 读源盘 ----------
files = {n: (l, z) for n, l, z in sc.list_files()}
comn_lba, comn_sz = files['STDATA/COMNCHAR.PAC']
comn = bytearray(sc.read_at(SRC, comn_lba, comn_sz))
with open(SRC, 'rb') as f:
    f.seek(DIALOG_SEC * SEC + USER_OFF); dsec = bytearray(f.read(2048))
nptr = dsec[0] // 2
ptrs = list(struct.unpack_from('<%dH' % nptr, dsec, 0))
TBL_END = nptr * 2
assert TBL_END == 0x3e

# ---------- 3. ★序幕式文本重建：长度可变、零填充 ----------
def serialize(toks):
    """toks: [(kind, val_bytes)] → 顺序拼接字节（控制符/标点/文本一视同仁）"""
    out = bytearray()
    for kind, val in toks:
        out += val
    return bytes(out)

new_bodies = []
old_total = new_total = 0
for i in range(nptr):
    st = TBL_END + ptrs[i]
    en = TBL_END + ptrs[i + 1] if i + 1 < nptr else None
    if en is None:
        en = st
        while en < 2048 and not (dsec[en:en + 4] == b'\x00\x00\x00\x00'):
            en += 1
    raw = bytes(dsec[st:en])
    new_toks = []
    for kind, val, off in split.tokenize(raw):
        if kind == 'TEXT' and (i, off) in TRANS:
            eb = encode(TRANS[(i, off)])
            old_total += len(val); new_total += len(eb)
            new_toks.append((kind, eb))
        else:
            new_toks.append((kind, val))       # 控制符/FF/TERM/ZERO/未译run 原样，相对顺序不动
    new_bodies.append(serialize(new_toks))
print('[text] 有译文 run %dB → %dB（零填充，长度可变，控制符相对顺序保留）' % (old_total, new_total))

# ---------- 4. ★重排指针表（序幕 41 号工具同款） ----------
region = bytearray(2048)
struct.pack_into('<H', region, 0, TBL_END)     # ptr[0] = 表长 = 0x3e
acc = TBL_END
for i in range(1, nptr):
    acc += len(new_bodies[i - 1])
    struct.pack_into('<H', region, 2 * i, acc)
pos = TBL_END + ptrs[0]                          # 段0起点 = 62 + 62 = 124
for b in new_bodies:
    region[pos:pos + len(b)] = b; pos += len(b)
# 尾部其余保持 0（new_bodies 缩短后自然空出）

# 校验：用写出的指针表重新定位每段，内容必须逐字节等于 new_body
chk = struct.unpack_from('<%dH' % nptr, region, 0)
for i in range(nptr):
    s = TBL_END + chk[i]
    assert bytes(region[s:s + len(new_bodies[i])]) == new_bodies[i], '段%d 指针重定位校验失败' % i
# 控制骨架：每段 ff/ctrl/TERM 的字节序列必须与原版一致（只位置变，序列不变）
for i in range(nptr):
    st = TBL_END + ptrs[i]
    en = TBL_END + ptrs[i + 1] if i + 1 < nptr else None
    if en is None:
        en = st
        while en < 2048 and not (dsec[en:en + 4] == b'\x00\x00\x00\x00'): en += 1
    so = [(k, bytes(v)) for k, v, o in split.tokenize(bytes(dsec[st:en])) if k in ('FF', 'CTRL', 'TERM', 'ZERO', 'FFUNK')]
    sn = [(k, bytes(v)) for k, v in [(t[0], t[1]) for t in split.tokenize(new_bodies[i])] if k in ('FF', 'CTRL', 'TERM', 'ZERO', 'FFUNK')]
    assert so == sn, '段%d 控制骨架变化: %s != %s' % (i, so, sn)
print('[verify] %d 段指针重定位OK；控制骨架(FF/CTRL/TERM/ZERO)序列逐段一致' % nptr)

# ---------- 5. 字模补绘 ----------
font = bytearray(comn[FONT_BASE:FONT_BASE + FONT_LEN])
for ch in miss:
    font105.set_cell(font, mapC[ch], cache[ch])
comn[FONT_BASE:FONT_BASE + FONT_LEN] = font
print('[font] COMNCHAR@%#x 补绘 %d 格' % (FONT_BASE, len(miss)))

# ---------- 6. 写回镜像（EDC/ECC） ----------
os.makedirs(OUT_DIR, exist_ok=True)
out_t1 = OUT_DIR + '/' + T1
shutil.copyfile(SRC, out_t1)
patches = {DIALOG_SEC: region}
orig_comn = bytearray(sc.read_at(SRC, comn_lba, comn_sz))
for i in range(0, FONT_LEN, 2048):
    fo = FONT_BASE + i
    new = bytes(font[i:i + 2048]); old = bytes(orig_comn[fo:fo + 2048])
    if new != old:
        sec = comn_lba + fo // 2048; off = fo % 2048
        buf = patches.setdefault(sec, bytearray(bytes(orig_comn[(sec - comn_lba) * 2048:(sec - comn_lba) * 2048 + 2048])))
        buf[off:off + 2048] = new
with open(out_t1, 'r+b') as f:
    for sec, data in sorted(patches.items()):
        f.seek(sec * SEC + USER_OFF); f.write(bytes(data))
    for sec in sorted(patches):
        f.seek(sec * SEC); s = bytearray(f.read(SEC))
        assert s[15] == 2 and not (s[18] & 0x20), '扇区%d非form1' % sec
        ps1.fix_sector(s); f.seek(sec * SEC); f.write(bytes(s))
print('[image] 改写 %d 扇区（对话 %d + COMNCHAR %s），EDC/ECC 已重算' % (
    len(patches), DIALOG_SEC, sorted(k for k in patches if k != DIALOG_SEC)))

for k in (2, 3, 4):
    shutil.copyfile(SRC_DIR + '/Rockman 8 (CN) (Track %d).bin' % k,
                    OUT_DIR + '/Rockman 8 (CN) (Track %d).bin' % k)
shutil.copyfile(SRC_DIR + '/Rockman 8 (CN).cue', OUT_DIR + '/Rockman 8 (CN).cue')

json.dump({'ch2cell': mapC, 'newglyph': {ch: mapC[ch] for ch in miss}},
          open(ROOT + '/03_洛克人8/_dbg/mm8/hack_chartable_C.json', 'w', encoding='utf-8'),
          ensure_ascii=False, indent=1)
print('\nOK → ' + OUT_DIR)
