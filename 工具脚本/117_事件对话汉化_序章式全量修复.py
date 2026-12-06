#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""117_事件对话汉化_序章式全量修复.py —— 完全照搬序章41号工具的正确逻辑

★★ 2026-11-21 全量修复（用户5张截图反馈）：
   旧版(115)逐 run 硬对译日语碎片 → 中文语序不通、半句分页、假名残留、
   用词脱离上下文。序章(41号)汉化得好，是因为：
     ① 译文按【中文语义/语序】重组，长度可变（不逐字硬对）
     ② 重排指针表（长度可变后必须重排）
     ③ 保留段0前缀（表尾到段0之间的62B有效数据）—— v6 失败真因就是漏了它
     ④ 单个00=假名あ（属文本，要译/丢弃）；连续00=等待控制（保留）
     ⑤ 语气词 run 丢弃、句尾标点去重

   本脚本复用 41 号工具逐行等价逻辑，作用于隐藏扇区 171977。
   译文表 = stage5_translation_v9.py（run级 + 假名あ级）。

用法: MM8_OUT=<目录> python 117_...py
"""
import os, sys, json, struct, shutil, importlib.util as u
ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
os.chdir(ROOT); sys.path.insert(0, '99_公共/工具')

OUT_DIR = os.environ.get('MM8_OUT', ROOT + '/03_洛克人8/成品_事件对话测试v9')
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
TR = loadmod('tr', ROOT + '/03_洛克人8/_dbg/stage5_translation_v9.py')
TRANS = TR.TRANS

# ---------- 码表 mapC ----------
A = json.load(open(ROOT + '/03_洛克人8/_dbg/mm8/hack_chartable_A.json', encoding='utf-8'))['ch2cell']
mapC = dict(A)
SYMBOL = {'·': 0xbc, '（': 0xc7, '）': 0xc8, '↓': 0xbb, '↑': None,
          '！': 0xc1, '？': 0xc2, '，': 0xbf, '♪': 0xc0, '…': 0xbd}
for ch, code in SYMBOL.items():
    if code is not None and ch not in mapC:
        mapC[ch] = code
BLANK = '\x00BLANK'   # 特殊标记：按原run长度填0x9E真空白格(不删字节,避免空页破坏分页状态机)
miss = []
for k, txt in TRANS.items():
    if txt == BLANK: continue          # BLANK 不是真文本,跳过补绘检测
    for ch in txt:
        if ch == ' ': continue         # ★空格=真空白0x9E,不补绘(句尾留白用)
        if ch not in mapC and ch not in miss:
            miss.append(ch)
miss.append('↑'); miss = list(dict.fromkeys(miss))

CONTROL = {0x00, 0x7e, 0xfc, 0xfd, 0xfe, 0xff}
with open(SRC, 'rb') as _f:
    _f.seek(DIALOG_SEC * SEC + USER_OFF); _d0 = _f.read(2048)
_n = _d0[0] // 2; _pts = list(struct.unpack_from('<%dH' % _n, _d0, 0)); _T = _n * 2
dialogue_used = set()
for _i in range(_n):
    _st = _T + _pts[_i]
    _en = _T + _pts[_i + 1] if _i + 1 < _n else 0
    if _en > _st: dialogue_used.update(_d0[_st:_en])
used = set(mapC.values()) | CONTROL | dialogue_used
free = sorted(c for c in range(0x74, 0xe0) if c not in used)
assert len(free) >= len(miss), '空闲格不足 需%d 有%d' % (len(miss), len(free))
for ch, cell in zip(miss, free[:len(miss)]):
    mapC[ch] = cell
print('[mapC] mapA %d + 补绘 %d: %s' % (len(A), len(miss), ' '.join('%s@%02x' % (c, mapC[c]) for c in miss)))
cache = {ch: b''.join(font105.render_char(ch)) for ch in miss}

def encode(txt):
    out = bytearray()
    for ch in txt:
        if ch == ' ':                # ★空格→真空白格0x9E(句尾留白,不补绘)
            out.append(0x9e); continue
        if ch not in mapC: raise SystemExit('mapC 缺字符 %r' % ch)
        out.append(mapC[ch])
    return bytes(out)

# ---------- 序章41号口径 tokenize ----------
FF_ARGS = {0x01: 0, 0x02: 0, 0x06: 0, 0x10: 1, 0x12: 1, 0x13: 1, 0x14: 1, 0x15: 1}
CTRL_BYTES = {0x00, 0xfc, 0xfd, 0xfe, 0xff}
TERM = {0xbf, 0xc0, 0xc1, 0xc2, 0xc3}
MAPPED_PUNCT = {0xbf: '，', 0xc1: '！', 0xc2: '？', 0xc3: '▼', 0xc0: '♪'}

def tokenize(buf, start, end):
    """完全对齐41号: ff/ctrl/punct/text; 单00后跟文本=假名あ(A); 连续00=ctrl"""
    toks = []; i = start; a_idx = 0
    while i < end:
        b = buf[i]
        if b == 0xff:
            # ★序章41号原版越界检查：段尾孤立 ff 不能吞并下一段字节
            if i + 1 >= end:
                toks.append(('ff', bytes([b]), None)); i += 1; continue
            code = buf[i + 1]
            na = FF_ARGS.get(code)
            if na is None:
                toks.append(('ff', bytes(buf[i:i + 2]), None)); i += 2; continue
            if i + 2 + na > end:
                toks.append(('ff', bytes([b]), None)); i += 1; continue
            toks.append(('ff', bytes(buf[i:i + 2 + na]), None)); i += 2 + na
        elif b in (0xfc, 0xfd, 0xfe, 0x7e):
            toks.append(('ctrl', bytes([b]), None)); i += 1
        elif b == 0x00:
            j = i
            while j < end and buf[j] == 0: j += 1
            if j - i == 1 and j < end and buf[j] not in CTRL_BYTES and buf[j] not in TERM:
                toks.append(('A', b'\x00', a_idx)); a_idx += 1   # 假名あ
            else:
                toks.append(('ctrl', bytes(buf[i:j]), None))      # 等待
            i = j
        elif b in TERM:
            toks.append(('punct', bytes([b]), None)); i += 1
        else:
            j = i
            while j < end and buf[j] not in CTRL_BYTES and buf[j] not in TERM: j += 1
            toks.append(('text', bytes(buf[i:j]), i - start)); i = j  # off=段内偏移
    return toks

# ---------- 读源盘 ----------
files = {n: (l, z) for n, l, z in sc.list_files()}
comn_lba, comn_sz = files['STDATA/COMNCHAR.PAC']
comn = bytearray(sc.read_at(SRC, comn_lba, comn_sz))
with open(SRC, 'rb') as f:
    f.seek(DIALOG_SEC * SEC + USER_OFF); dsec = bytearray(f.read(2048))
nptr = dsec[0] // 2
ptrs = list(struct.unpack_from('<%dH' % nptr, dsec, 0))
TBL_END = nptr * 2
assert TBL_END == 0x3e

def seg_end(i):
    if i + 1 < nptr: return TBL_END + ptrs[i + 1]
    st = TBL_END + ptrs[i]; en = st
    while en < 2048 and not (dsec[en:en + 4] == b'\x00\x00\x00\x00'): en += 1
    return en

# 段0前缀（表尾..段0起点）—— v6 失败真因，必须原样保留
SEG0_START = TBL_END + ptrs[0]
PREFIX = bytes(dsec[TBL_END:SEG0_START])
print('[prefix] 段0前缀 %d B: %s' % (len(PREFIX), PREFIX.hex()[:40]))

# ---------- 按序号逐段重建（序章 emit_block 等价） ----------
new_bodies = []
for i in range(nptr):
    st = TBL_END + ptrs[i]; en = seg_end(i)
    if en <= st:
        new_bodies.append(bytes(dsec[st:en])); continue
    toks = tokenize(dsec, st, en)
    out = []
    k = 0
    p_idx = 0   # ★段内标点序号（供 (段,'P',序号) 在该标点后插句尾留白）
    while k < len(toks):
        kind, val, koff = toks[k]
        if kind == 'text':
            key = (i, koff)
            t = TRANS.get(key)
            if t is None:
                out.append((kind, val)); k += 1; continue
            if t == BLANK:
                # ★空白占位：按原run长度填0x9E真空白格——长度/控制符绝对位置分毫不动,
                #   避免译空删字节造成"FC结尾空页"→引擎分页状态机乱→框残留(21-54/22-02实机教训)
                out.append(('text', bytes([0x9e]) * len(val)))
                k += 1; continue
            if t:
                out.append(('text', encode(t)))
            # 标点去重：译文末字已含终止标点 → 吃掉紧随 punct
            j = k + 1
            if j < len(toks) and toks[j][0] == 'punct' and t:
                _pc = toks[j][1][0] if isinstance(toks[j][1], (bytes, bytearray)) else toks[j][1]
                # ★只去重"译文末字==该标点"；♪(c0) 是独立音符，必须原样保留
                #   （41号工具有 or p==0xc0，但那是它译文主动含♪；本表不含，删它会破坏控制符序列）
                if MAPPED_PUNCT.get(_pc) == t[-1]:
                    j += 1
            k = j; continue
        elif kind == 'A':
            key = (i, 'A', koff)
            t = TRANS.get(key, '')
            if t:
                out.append(('text', encode(t)))
            # 否则丢弃假名あ
            k += 1; continue
        elif kind == 'punct':
            out.append((kind, val))
            # ★句尾留白：译文表 (段,'P',标点序号) 指定在该标点之后插真空白格
            pad = TRANS.get((i, 'P', p_idx), '')
            if pad:
                out.append(('text', encode(pad)))
            p_idx += 1
            k += 1; continue
        else:
            out.append((kind, val)); k += 1
    body = b''.join(v for _, v in out)
    new_bodies.append(body)

# ---------- 重排指针表（序章 rebuild_region 等价） ----------
region = bytearray(2048)
struct.pack_into('<H', region, 0, TBL_END)   # ptr[0]=表长
region[TBL_END:SEG0_START] = PREFIX          # ★保留前缀（v6 漏了这里）
pos = SEG0_START
for i in range(nptr):
    if i > 0:
        struct.pack_into('<H', region, 2 * i, pos - TBL_END)
    region[pos:pos + len(new_bodies[i])] = new_bodies[i]
    pos += len(new_bodies[i])
assert pos < 2048, '扇区溢出 %d' % pos

# ---------- 校验 ----------
# 1) 前缀一致
assert bytes(region[TBL_END:SEG0_START]) == PREFIX, '前缀被改'
# 2) 指针重定位逐段一致
chk = struct.unpack_from('<%dH' % nptr, region, 0)
for i in range(nptr):
    s = TBL_END + chk[i]
    assert bytes(region[s:s + len(new_bodies[i])]) == new_bodies[i], '段%d 重定位失败' % i
# 3) 真控制符(FF/CTRL/PUNCT)序列逐段与原版一致（含标点去重后的允许差异）
def ctrl_sig(toks):
    return [(k, bytes(v)) for k, v, _ in toks if k in ('ff', 'ctrl', 'punct')]
diff_segs = []
for i in range(nptr):
    st = TBL_END + ptrs[i]; en = seg_end(i)
    if en <= st: continue
    so = ctrl_sig(tokenize(dsec, st, en))
    sn = ctrl_sig(tokenize(region, TBL_END + chk[i], TBL_END + chk[i] + len(new_bodies[i])))
    if so != sn: diff_segs.append(i)
print('[check] 指针重定位全过；控制符序列有差异的段(标点去重所致):', diff_segs)

# ---------- 字模补绘 ----------
font = bytearray(comn[FONT_BASE:FONT_BASE + FONT_LEN])
for ch in miss:
    font105.set_cell(font, mapC[ch], cache[ch])
comn[FONT_BASE:FONT_BASE + FONT_LEN] = font

# ---------- 写盘 ----------
os.makedirs(OUT_DIR, exist_ok=True)
out_t1 = OUT_DIR + '/' + T1
shutil.copyfile(SRC, out_t1)
patches = {DIALOG_SEC: region}
orig_comn = bytearray(sc.read_at(SRC, comn_lba, comn_sz))
for off0 in range(0, FONT_LEN, 2048):
    fo = FONT_BASE + off0
    new = bytes(font[off0:off0 + 2048]); old = bytes(orig_comn[fo:fo + 2048])
    if new != old:
        sec = comn_lba + fo // 2048
        buf = patches.setdefault(sec, bytearray(bytes(orig_comn[(sec - comn_lba) * 2048:(sec - comn_lba) * 2048 + 2048])))
        buf[fo % 2048:fo % 2048 + 2048] = new
with open(out_t1, 'r+b') as f:
    for sec, data in sorted(patches.items()):
        f.seek(sec * SEC + USER_OFF); f.write(bytes(data))
    for sec in sorted(patches):
        f.seek(sec * SEC); s = bytearray(f.read(SEC))
        assert s[15] == 2 and not (s[18] & 0x20), '扇区%d非form1' % sec
        ps1.fix_sector(s); f.seek(sec * SEC); f.write(bytes(s))
print('[image] 改写 %d 扇区，EDC/ECC 重算' % len(patches))
for k in (2, 3, 4):
    shutil.copyfile(SRC_DIR + '/Rockman 8 (CN) (Track %d).bin' % k, OUT_DIR + '/Rockman 8 (CN) (Track %d).bin' % k)
shutil.copyfile(SRC_DIR + '/Rockman 8 (CN).cue', OUT_DIR + '/Rockman 8 (CN).cue')
json.dump({'ch2cell': mapC, 'newglyph': {ch: mapC[ch] for ch in miss}},
          open(ROOT + '/03_洛克人8/_dbg/mm8/hack_chartable_C.json', 'w', encoding='utf-8'),
          ensure_ascii=False, indent=1)
print('\nOK → ' + OUT_DIR)
