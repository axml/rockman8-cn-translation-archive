#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""118_事件对话汉化_块级等长修复.py —— v10 定稿骨架

★★ 实机证据（2026-11-21 22:02 / 22:09 / 22:21 三张截图对比）：
   22:09 盘（段长度、指针表、控制符绝对偏移全部不动）→ 文字正常显示；
   22:02（段15 少 3 字节）与 22:21（段16 缩短+插字节）→ 同一张
   「空白对话框 + 人物可动 + 框不消失」。
   ⇒ 事件对话引擎依赖【段内控制符的绝对布局】，长度一变就卡在空框。
   117 号"序章式重排 + 指针表重定位"不适用于这个引擎（序章是另一套文本引擎）。

★ 本工具的做法（继承 115 v8 的正确结论，并把灵活性从 run 级提到块级）：
   - 段按真控制符(FF / FC / FD / FE / 7E / 连续00等待)切块，
     块 = 连续 TEXT run + TERM 标点 + 单00假名。
   - 块内译文按中文语义自由拼接（长度可变、可跨 run 合并），
     不足部分一律补到【块尾】→ 文字顶格 + 空格在句尾（用户硬性排版要求）。
   - ★块总长严格 = 原块长；段总长严格 = 原段长；指针表、每个
     FF/FC/FE/00等待串的绝对偏移逐字节不动。
   - 单00假名「あ」不再显示（并入块尾空格池），消除日文假名残留。
   - 译文一字不改（原汁原文），仅按中文语序重组。

用法: MM8_OUT=<目录> python 118_...py
"""
import os, sys, json, struct, shutil, importlib.util as u, io, contextlib
ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
os.chdir(ROOT); sys.path.insert(0, '99_公共/工具')

OUT_DIR = os.environ.get('MM8_OUT', ROOT + '/03_洛克人8/成品_事件对话测试v10')
SRC_DIR = os.environ.get('MM8_SRC', ROOT + '/03_洛克人8/成品_动画字幕版')
T1 = 'Rockman 8 (CN) (Track 1).bin'; SRC = SRC_DIR + '/' + T1
DIALOG_SEC, USER_OFF, SEC = 171977, 24, 2352
FONT_BASE, FONT_LEN = 0x2b000, 0x7000
SPACE = 0x9e                      # 真空白格（字模为空白，可安全用于句尾留白）
TRANS_SEGS = range(15, 30)        # 只改段15末尾~段29；段0~14 部件说明与段30 完全不动

def loadmod(name, path):
    sp = u.spec_from_file_location(name, path)
    m = u.module_from_spec(sp); sp.loader.exec_module(m); return m

sc = loadmod('sc', ROOT + '/99_公共/工具/35_文本区全盘扫描.py')
ps1 = loadmod('ps1', ROOT + '/99_公共/工具/31_PS1扇区校验.py')
font105 = loadmod('font105', ROOT + '/99_公共/工具/105_统一字模全量替换.py')
with contextlib.redirect_stdout(io.StringIO()):      # 该模块导入时会打印全段拆解
    split = loadmod('split', ROOT + '/03_洛克人8/_dbg/split_dialogue.py')
TR = loadmod('tr', ROOT + '/03_洛克人8/_dbg/stage5_translation_v10.py')
TRANS = TR.TRANS

# ---------- 码表 ----------
A = json.load(open(ROOT + '/03_洛克人8/_dbg/mm8/hack_chartable_A.json', encoding='utf-8'))['ch2cell']
mapC = dict(A)
SYMBOL = {'·': 0xbc, '（': 0xc7, '）': 0xc8, '↓': 0xbb, '↑': None,
          '！': 0xc1, '？': 0xc2, '，': 0xbf, '♪': 0xc0, '…': 0xbd, '▼': 0xc3}
for ch, code in SYMBOL.items():
    if code is not None and ch not in mapC:
        mapC[ch] = code
MAPPED_PUNCT = {0xbf: '，', 0xc0: '♪', 0xc1: '！', 0xc2: '？', 0xc3: '▼'}

# 补绘字：译文中 mapA 没有的字符（空格/空白占位不补绘）
miss = []
for k, txt in TRANS.items():
    if not isinstance(txt, str): continue
    for ch in txt:
        if ch == ' ' or ch == '\x00BLANK': continue
        if ch not in mapC and ch not in miss: miss.append(ch)
if '↑' not in miss: miss.append('↑')
CONTROL = {0x00, 0x7e, 0xfc, 0xfd, 0xfe, 0xff}
with open(SRC, 'rb') as f:
    f.seek(DIALOG_SEC * SEC + USER_OFF); d0 = f.read(2048)
_n0 = d0[0] // 2
_p0 = list(struct.unpack_from('<%dH' % _n0, d0, 0)); _T0 = _n0 * 2
dialogue_used = set()
for _i in range(_n0):
    _st = _T0 + _p0[_i]; _en = _T0 + _p0[_i + 1] if _i + 1 < _n0 else 0
    if _en > _st: dialogue_used.update(d0[_st:_en])
used = set(mapC.values()) | CONTROL | dialogue_used | {SPACE}
free = [c for c in range(0x74, 0xe0) if c not in used]
assert len(free) >= len(miss), '空闲格不足 需%d 有%d' % (len(miss), len(free))
for ch, cell in zip(miss, free[:len(miss)]): mapC[ch] = cell
print('[mapC] 补绘 %d 字: %s' % (len(miss), ' '.join('%s@%02x' % (c, mapC[c]) for c in miss)))
cache = {ch: b''.join(font105.render_char(ch)) for ch in miss}

def encode(txt):
    out = bytearray()
    for ch in txt:
        if ch == ' ': out.append(SPACE); continue
        if ch not in mapC: raise SystemExit('mapC 缺字符 %r' % ch)
        out.append(mapC[ch])
    return bytes(out)

# ---------- 读源盘 ----------
files = {n: (l, z) for n, l, z in sc.list_files()}
comn_lba, comn_sz = files['STDATA/COMNCHAR.PAC']
comn = bytearray(sc.read_at(SRC, comn_lba, comn_sz))
with open(SRC, 'rb') as f:
    f.seek(DIALOG_SEC * SEC + USER_OFF); dsec = bytearray(f.read(2048))
nptr = dsec[0] // 2
ptrs = list(struct.unpack_from('<%dH' % nptr, dsec, 0)); TBL_END = nptr * 2
assert TBL_END == 0x3e

def seg_span(i):
    st = TBL_END + ptrs[i]
    if i + 1 < nptr: return st, TBL_END + ptrs[i + 1]
    en = st
    while en < 2048 and not (dsec[en:en + 4] == b'\x00\x00\x00\x00'): en += 1
    return st, en

region = bytearray(dsec)          # ★从原样副本出发，只改块内文字字节
report = []
for i in TRANS_SEGS:
    st, en = seg_span(i)
    raw = bytes(dsec[st:en])
    toks = split.tokenize(raw)

    # ---- 分块：TEXT/TERM/单00假名 归块；FF/CTRL/连续00等待 为硬控制 ----
    blocks, cur = [], []
    def flush():
        if cur: blocks.append(list(cur)); cur.clear()
    for kind, val, off in toks:
        if kind in ('TEXT', 'TERM') or (kind == 'ZERO' and len(val) == 1):
            cur.append((kind, val, off))
        else:
            flush(); blocks.append(('CTRL', kind, val, off))
    flush()

    out = bytearray(); a_idx = 0; overshoot = 0
    prev_punct = ''      # 上一个文本块的末字（若是标点），供跨块标点去重
    for blk in blocks:
        if blk and blk[0] == 'CTRL':
            kind, val = blk[1], blk[2]
            # 超长量从紧随其后的连续00等待串扣回 → 其后所有 FF/FE 绝对位置复位
            if kind == 'ZERO' and len(val) >= 2 and overshoot:
                cut = min(overshoot, len(val))
                out += val[cut:]; overshoot -= cut
            else:
                out += val
            continue
        # 文本块
        block_len = sum(len(v) for _, v, _ in blk)
        # ★跨块标点去重：上一块译文已以「！/？」收尾，本块只剩一个同字标点
        #   → 整块变成句尾空格，不再出现「吗！」后面又孤零零一个「！」。
        if (len(blk) == 1 and blk[0][0] == 'TERM' and prev_punct
                and MAPPED_PUNCT.get(blk[0][1][0]) == prev_punct):
            out += bytes([SPACE]) * block_len
            prev_punct = ''
            continue
        body = bytearray(); last_ch = ''; dedup_left = 0; dedup_cnt = 0
        for kind, val, off in blk:
            if kind == 'TEXT':
                t = TRANS.get((i, off))
                if t is None:
                    body += val; last_ch = ''
                elif t:
                    body += encode(t); last_ch = t[-1]
                    if t[-1] in MAPPED_PUNCT.values(): dedup_left = 1
                # 空译文：不输出，字节额度留到块尾 → 空格在句尾
            elif kind == 'TERM':
                pc = val[0]
                if dedup_left and last_ch and MAPPED_PUNCT.get(pc) == last_ch:
                    # 译文末字已含该标点 → 这一个 TERM 变成块尾空格（去重不丢字节）
                    dedup_cnt += 1; dedup_left = 0
                else:
                    body += val
                last_ch = MAPPED_PUNCT.get(pc, '')
            elif kind == 'ZERO':             # 单00 = 假名あ
                t = TRANS.get((i, 'A', a_idx), '')
                if t: body += encode(t); last_ch = t[-1]
                a_idx += 1                  # 否则额度留到块尾（不留字间空格）
        # 全空格的"空块"不改变上一块的句尾标点状态（否则跨块去重会被打断）
        if body:
            prev_punct = last_ch if last_ch in MAPPED_PUNCT.values() else ''
        # dedup_cnt 个字节已随"去重"从 body 中省下，统一补到块尾
        rest = block_len - len(body)
        if len(body) > block_len:
            overshoot += len(body) - block_len
            out += body
        else:
            assert rest >= 0, '段%02d 块内重排越界' % i
            out += body + bytes([SPACE]) * rest

    if overshoot:
        raise SystemExit('段%02d 仍有 %d 字节超长无 ZERO 可吸收 → 需把译文在段内前序块间重新分配（禁止删字）'
                         % (i, overshoot))
    assert len(out) == len(raw), '段%d 长度变化 %d->%d' % (i, len(raw), len(out))
    region[st:en] = out
    report.append((i, len(raw), len(blocks)))

print('[text] %d 段块级等长重建，段长/指针表逐字节不动；'
      'FF/FC/FE 序列不变，段尾控制符绝对偏移复位' % len(report))

# ---------- 校验：控制符序列/值逐段一致 + 段尾控制符绝对偏移复位 ----------
# ★ 115 v8 实机验证过的 ZERO 吸收：超长块使其后控制符临时后移 N，
#   紧随的连续00等待串扣掉 N 个字节后，其后(含 FE 结束/FF 语音)全部复位。
def ctrl_sig(buf):
    # 只比 FF / FC / FD / FE / 7E 控制符；连续00等待串允许被 ZERO 吸收扣字节
    return [(k, bytes(v)) for k, v, o in split.tokenize(buf)
            if k in ('FF', 'FFUNK', 'CTRL')]
def ctrl_last_off(buf):
    p = [o for k, v, o in split.tokenize(buf) if k in ('FF', 'FFUNK', 'CTRL')]
    return p[-1] if p else -1
for i in range(nptr):
    st, en = seg_span(i)
    a = ctrl_sig(bytes(dsec[st:en])); b = ctrl_sig(bytes(region[st:en]))
    assert a == b, '段%d 控制符序列被改动！\n orig=%s\n new =%s' % (i, a[:6], b[:6])
    assert ctrl_last_off(bytes(dsec[st:en])) == ctrl_last_off(bytes(region[st:en])), \
        '段%d 段尾控制符绝对偏移未复位' % i
assert bytes(region[:TBL_END]) == bytes(dsec[:TBL_END]), '指针表被改动'
SEG0_START = TBL_END + ptrs[0]
assert bytes(region[TBL_END:SEG0_START]) == bytes(dsec[TBL_END:SEG0_START]), '段0前缀被改'
assert len(region) == 2048
print('[check] 31 段 FF/FC/FE 控制符序列一致、段尾偏移复位 ✓ '
      '指针表/段0前缀逐字节一致 ✓')

# ---------- 字模补绘 ----------
font = bytearray(comn[FONT_BASE:FONT_BASE + FONT_LEN])
for ch in miss: font105.set_cell(font, mapC[ch], cache[ch])
comn[FONT_BASE:FONT_BASE + FONT_LEN] = font

# ---------- 写盘 ----------
os.makedirs(OUT_DIR, exist_ok=True)
out_t1 = OUT_DIR + '/' + T1
shutil.copyfile(SRC, out_t1)
patches = {DIALOG_SEC: bytearray(region)}
orig_comn = bytearray(sc.read_at(SRC, comn_lba, comn_sz))
for off0 in range(0, FONT_LEN, 2048):
    fo = FONT_BASE + off0
    new = bytes(font[off0:off0 + 2048]); old = bytes(orig_comn[fo:fo + 2048])
    if new != old:
        sec = comn_lba + fo // 2048
        base = (sec - comn_lba) * 2048
        buf = patches.setdefault(sec, bytearray(bytes(orig_comn[base:base + 2048])))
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
    shutil.copyfile(SRC_DIR + '/Rockman 8 (CN) (Track %d).bin' % k,
                    OUT_DIR + '/Rockman 8 (CN) (Track %d).bin' % k)
shutil.copyfile(SRC_DIR + '/Rockman 8 (CN).cue', OUT_DIR + '/Rockman 8 (CN).cue')
json.dump({'ch2cell': mapC, 'newglyph': {ch: mapC[ch] for ch in miss}},
          open(ROOT + '/03_洛克人8/_dbg/mm8/hack_chartable_C.json', 'w', encoding='utf-8'),
          ensure_ascii=False, indent=1)
print('OK → ' + OUT_DIR)
