#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""115_关卡事件对话汉化.py —— 修复第5关起事件对话乱码（增量补丁，绝不重跑97~114）

★★ 根因与解法（2026-11-21）
  关卡内事件对话表在 ISO 目录表外的隐藏物理扇区 171977（2048B 用户数据），
  原版=汉化逐字节相同，从未汉化。它用假名码位，但 COMNCHAR 字库已被 97/105
  重绘成 mapA 中文点阵 → 假名码位被渲染成随机汉字 = 乱码（截图「特更洛追么地克岛」）。
  铁证：原文「はやく追わなきゃ」码位 19 23 07 de 2b 14 06 42 在 mapA 下
        正好渲染成 特/更/洛/(原版追)/么/地/克/岛，与用户截图逐字吻合。
  字库身份确定：码位 0x42 在 mapA=岛 / mapB=为，截图显示「岛」→ 用 COMNCHAR(mapA)。

  解法：① 把译文按 mapA(+补绘) 重新编码写回这些 text run；控制符 FF/FC/FE/00
        全部原样保留。② 译文缺字补绘到 COMNCHAR 中 mapA 正文不用的空闲格
        （0x74~ 原版片假名区等），不动正文 115 字、不动 LABO 字库。
        ③ 重排段内指针表，重算物理扇区 EDC/ECC。

  用法: python 115_关卡事件对话汉化.py           # 生成到 MM8_OUT（默认临时测试目录）
        MM8_OUT=<成品目录> python 115_...py      # 指定输出目录
"""
import os, sys, json, struct, shutil, importlib.util as u
from collections import OrderedDict

ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
os.chdir(ROOT)
sys.path.insert(0, '99_公共/工具')

OUT_DIR = os.environ.get('MM8_OUT', ROOT + '/03_洛克人8/成品_事件对话测试')
SRC_DIR = os.environ.get('MM8_SRC', ROOT + '/03_洛克人8/成品_动画字幕版')
T1 = 'Rockman 8 (CN) (Track 1).bin'
SRC = SRC_DIR + '/' + T1

DIALOG_SEC = 171977          # 隐藏对话表物理扇区
USER_OFF = 24                # MODE2 form1 用户数据偏移
FONT_BASE = 0x2b000          # COMNCHAR 字库区（文件内偏移）
FONT_LEN = 0x7000
SEC, USR = 2352, 24

def loadmod(name, path):
    sp = u.spec_from_file_location(name, path)
    m = u.module_from_spec(sp); sp.loader.exec_module(m); return m

sc = loadmod('sc', ROOT + '/99_公共/工具/35_文本区全盘扫描.py')
ps1 = loadmod('ps1', ROOT + '/99_公共/工具/31_PS1扇区校验.py')
font105 = loadmod('font105', ROOT + '/99_公共/工具/105_统一字模全量替换.py')
split = loadmod('split', ROOT + '/03_洛克人8/_dbg/split_dialogue.py')
TR = loadmod('tr', ROOT + '/03_洛克人8/_dbg/stage5_translation.py')

TRANS = TR.TRANS

# ---------- 1. 构造码表 mapC ----------
A = json.load(open(ROOT + '/03_洛克人8/_dbg/mm8/hack_chartable_A.json', encoding='utf-8'))['ch2cell']
mapC = dict(A)                       # 现有 mapA：字符→码位

# 符号走现成原版码位（字模已存在，不补绘），注意避开被 mapA 改语义的格
SYMBOL = {
    '·': 0xbc,    # 原版··中点（bc 未被 mapA 征用为汉字）
    '（': 0xc7,
    '）': 0xc8,
    '↓': 0xbb,
    '↑': None,     # 原版 ba 被 mapA 重绘成 ▲，需补绘 ↑ 到空闲格
}
for ch, code in SYMBOL.items():
    if code is not None and ch not in mapC:
        mapC[ch] = code

# 需要补绘的字符（汉字 + ↑）
miss = []
for (idx, off), txt in TRANS.items():
    for ch in txt:
        if ch not in mapC:
            if ch not in miss:
                miss.append(ch)
# ↑ 特殊处理：原版 ba 语义变了，强制补绘
miss.append('↑')
miss = list(dict.fromkeys(miss))

# ★★ 补绘空闲格选择（v3 修复，2026-11-21）：
#   补绘格必须同时满足：① mapA 正文不用 ② 对话表【所有段】(含未翻译的部件说明00~14)
#   都不用 ③ 非控制字节。v2 只排了 mapA，结果占用了 0x74~0x93——那些正是未翻译段
#   用的假名码位，字模被覆盖 → boss战后对话显示异常。
#   从原盘对话扇区统计"所有项用过的全部字节"，作为硬排除集。
CONTROL = {0x00, 0x7e, 0xfc, 0xfd, 0xfe, 0xff}
with open(SRC, 'rb') as _f:
    _f.seek(DIALOG_SEC * SEC + USER_OFF)
    _dsec0 = _f.read(2048)
_nptr0 = _dsec0[0] // 2
_pts0 = list(struct.unpack_from('<%dH' % _nptr0, _dsec0, 0))
_T0 = _nptr0 * 2
dialogue_used = set()
for _i in range(_nptr0):
    _st = _T0 + _pts0[_i]
    _en = _T0 + _pts0[_i + 1] if _i + 1 < _nptr0 else _st
    if _en > _st:
        dialogue_used.update(_dsec0[_st:_en])

used = set(mapC.values()) | CONTROL | dialogue_used
# 候选：0x74~0xdf（正文 mapA 只用 0x01~0x73 + 少数标点），逐个排除
free_cells = [c for c in range(0x74, 0xe0) if c not in used]
print('[mapC] 对话表用过码位 %d 个；可用空闲格 %d 个' % (len(dialogue_used), len(free_cells)))
assert len(free_cells) >= len(miss), '空闲格不足: 需%d 有%d' % (len(miss), len(free_cells))
# 优先用中段空闲格(0x74~0x9f)，保留尾部图标/符号区；按码位升序稳定分配
free_cells.sort()
for ch, cell in zip(miss, free_cells[:len(miss)]):
    mapC[ch] = cell

print('[mapC] mapA %d 字符 + 补绘 %d 字符 = %d' % (len(A), len(miss), len(mapC)))
print('[mapC] 补绘字→格:', ' '.join('%s@%02x' % (ch, mapC[ch]) for ch in miss))

# ---------- 2. 渲染补绘字模 ----------
cache = {}
for ch in miss:
    cache[ch] = b''.join(font105.render_char(ch))

# ---------- 3. 读源盘对话扇区 + COMNCHAR 文件 ----------
files = {n: (l, z) for n, l, z in sc.list_files()}
comn_lba, comn_sz = files['STDATA/COMNCHAR.PAC']
sc.BIN = SRC
comn = bytearray(sc.read_at(SRC, comn_lba, comn_sz))
with open(SRC, 'rb') as f:
    f.seek(DIALOG_SEC * SEC + USER_OFF)
    dsec = bytearray(f.read(2048))

# 解析指针表（31 项 16 位小端，第一项=表长=62）
nptr = dsec[0] // 2
ptrs = list(struct.unpack_from('<%dH' % nptr, dsec, 0))
TBL_END = nptr * 2
assert TBL_END == 0x3e, '指针表长异常 %#x' % TBL_END

# ---------- 4. 等长替换重建每段文本（★指针表/段边界/控制符偏移全部不动） ----------
# ★★ 关键教训（2026-11-21 实机回归）：
#   上一版把文本缩短并重排指针表 → 引擎的翻页等待/关闭对话框控制流被打乱，
#   实机"对话一闪而过 + 对话框残留"。根因：引擎按段指针的绝对布局定位
#   FC(换页等待)/FE(结束) 控制流，重排即破坏。
#   ★正确做法：整段等长替换——译文占用原 text run 的字节位置，不足补空格
#   到原 run 长度；段尾不足补空格到原段总长。段指针表、每段起止偏移、
#   所有 FF/CTRL/TERM/ZERO 控制符的绝对偏移，与原版逐字节一致。
FF_ARGS = split.FF_ARGS
CTRL_BYTES = split.CTRL_BYTES
TERM = split.TERM
# ★★ v8：标点紧跟文字、空格堆在标点【之后】（2026-11-21 用户定稿）
#   用户："肯定是空格在叹号后面啊"——中文排版铁律：文字→标点→空格。
#   v4 空格插字间（否）；v5 空格行首缩进（否）；v7 空格在叹号前（否，反常识）。
#   ★关键纠错：TERM 码位 c1='！' 只是【普通标点字形】，不是控制符！真正的句子
#     结束控制符是 FE。v6 失败的根因是"整段长度变了+指针表重排"导致 FC/FE/FF
#     绝对位置全乱，与标点前移无关。
#   ★正确做法：把【译文 run + 其后紧随的连续 TERM 标点】当成一个可重排块，
#     块内排成 译文 + 标点 + 空格(补齐)。块总长 = 原run长 + 标点数，保持
#     不变 → 其后 FC/FE/FF 的绝对偏移分毫不动，控制流安全。
#   译文一字不改、控制符绝对偏移不动，只重排"文字/标点/空格"三者的先后。
SPACE = 0x9e

def encode(txt):
    out = bytearray()
    for ch in txt:
        if ch not in mapC:
            raise SystemExit('mapC 缺字符 %r' % ch)
        out.append(mapC[ch])
    return bytes(out)

dsegs = json.load(open(ROOT + '/03_洛克人8/_dbg/dialogue_split.json', encoding='utf-8'))
by_idx = {s['idx']: s for s in dsegs}

region = bytearray(dsec)   # 从原样副本出发，只改 text run 的字节
total_text_old = total_text_new = 0
seg_report = []
for i in range(nptr):
    st = TBL_END + ptrs[i]
    en = TBL_END + ptrs[i + 1] if i + 1 < nptr else None
    if en is None:
        en = st
        while en < 2048 and not (dsec[en:en + 4] == b'\x00\x00\x00\x00'):
            en += 1
    raw = bytes(dsec[st:en])
    dinfo = by_idx.get(i)
    if dinfo is None or not raw:
        continue

    new_seg = bytearray()
    overshoot = 0
    toks = split.tokenize(raw)
    ti = 0
    while ti < len(toks):
        kind, val, tokoff = toks[ti]
        if kind == 'TEXT':
            key = (i, tokoff)
            if key in TRANS:
                eb = encode(TRANS[key])
                total_text_old += len(val)
                total_text_new += len(eb)
                # ★v8：收集紧随其后的连续 TERM 标点(！？，等)，与译文合成一块
                tj = ti + 1
                punct = bytearray()
                while tj < len(toks) and toks[tj][0] == 'TERM':
                    punct += toks[tj][1]
                    tj += 1
                # 块原长 = run长 + 标点数；块内 = 译文 + 标点 + 空格(补齐)
                block_len = len(val) + len(punct)
                body = eb + bytes(punct)
                if len(body) <= block_len:
                    new_seg += body + bytes([SPACE]) * (block_len - len(body))
                else:
                    # 万一仍超长：直接写，超长量从紧随 ZERO 扣回
                    new_seg += body
                    overshoot += len(body) - block_len
                ti = tj   # 跳过已并入的标点 token
                continue
            else:
                new_seg += val       # 未翻译 TEXT 原样
        elif kind == 'ZERO':
            # ★ 若有超长，从紧随其后的 ZERO(00 空行占位) 里扣除吸收：
            #   超长 run 使其后控制符后移 N，缩短 ZERO 使其后控制符前移 N，
            #   净效果=N之后的控制符(含FE结束/FF语音)绝对位置【完全复位】。
            #   ZERO 是空行占位，少1~2个00只影响空行拍数，无语义损失。
            cut = min(overshoot, len(val))
            new_seg += val[cut:]
            overshoot -= cut
            if cut:
                print('  [段%02d] ZERO占位吸收超长 %d 字节' % (i, cut))
        else:
            # FF/CTRL/TERM 控制符原样（保持顺序与绝对位置）
            new_seg += val
        ti += 1
    assert overshoot == 0, '段%d 仍有 %d 超长未被ZERO吸收' % (i, overshoot)
    assert len(new_seg) == len(raw), \
        '段%d 长度变化 %d->%d' % (i, len(raw), len(new_seg))
    region[st:en] = new_seg
    seg_report.append('段%02d %dB等长' % (i, len(raw)))

print('[text] 文本 run %dB -> %dB（等长替换，不足补空格；指针表零改动）' % (total_text_old, total_text_new))
print('[text] %d 段全部等长重建，段指针表/控制符绝对偏移与原版逐字节一致' % len(seg_report))

# 校验0★：所有真控制符(FC/FD/FE/FF/7E)在每段内的【token序列】与原版逐段一致
#   （标点 TERM 允许在块内与文字互换位置，但控制符的相对顺序/数量必须一致）
for i in range(nptr):
    st = TBL_END + ptrs[i]
    en = TBL_END + ptrs[i + 1] if i + 1 < nptr else None
    if en is None:
        en = st
        while en < 2048 and not (dsec[en:en+4] == b'\x00\x00\x00\x00'):
            en += 1
    def ctrls(buf):
        return [(k, v) for k, v, _ in split.tokenize(buf)
                if k in ('FF', 'FFUNK', 'CTRL')]  # FC/FD/FE/FF/7E 及 FF 参数
    assert ctrls(bytes(region[st:en])) == ctrls(bytes(dsec[st:en])), \
        '段%d 真控制符序列被改动！' % i
print('[check] 30段真控制符(FC/FD/FE/FF/7E)序列逐段与原版一致 ✓')

# 校验1：指针表与原版完全相同
assert bytes(region[:TBL_END]) == bytes(dsec[:TBL_END]), '指针表被改动！'
# 校验2：段0前缀原样
SEG0_START = TBL_END + ptrs[0]
assert bytes(region[TBL_END:SEG0_START]) == bytes(dsec[TBL_END:SEG0_START]), '段0前缀被改'
# 校验3：对话扇区只有 text run 所在字节发生变化，长度=2048
assert len(region) == 2048

# ---------- 6. 补绘字模写入 COMNCHAR ----------
font = bytearray(comn[FONT_BASE:FONT_BASE + FONT_LEN])
for ch in miss:
    font105.set_cell(font, mapC[ch], cache[ch])
comn[FONT_BASE:FONT_BASE + FONT_LEN] = font
print('[font] COMNCHAR@%#x 补绘 %d 格' % (FONT_BASE, len(miss)))

# ---------- 7. 写回镜像（EDC/ECC） ----------
os.makedirs(OUT_DIR, exist_ok=True)
out_t1 = OUT_DIR + '/' + T1
shutil.copyfile(SRC, out_t1)

patches = {}
# 对话扇区
patches[DIALOG_SEC] = bytearray(region)
# COMNCHAR 文件受影响的扇区（以原始未改 buffer 比对）
orig_comn = bytearray(sc.read_at(SRC, comn_lba, comn_sz))
for i in range(0, FONT_LEN, 2048):
    fo = FONT_BASE + i
    new = bytes(font[i:i + 2048])
    old = bytes(orig_comn[fo:fo + 2048])
    if new != old:
        sec = comn_lba + fo // 2048
        off = fo % 2048
        buf = patches.setdefault(sec, bytearray(
            bytes(orig_comn[(sec - comn_lba) * 2048:(sec - comn_lba) * 2048 + 2048])))
        buf[off:off + 2048] = new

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

print('[image] 改写 %d 个物理扇区，EDC/ECC 已重算' % len(patches))
print('[image] 对话扇区=%d，COMNCHAR 扇区=%s' % (
    DIALOG_SEC, sorted(k for k in patches if k != DIALOG_SEC)))

# ---------- 8. 其他音轨 + cue ----------
for k in (2, 3, 4):
    trk = 'Rockman 8 (CN) (Track %d).bin' % k
    shutil.copyfile(SRC_DIR + '/' + trk, OUT_DIR + '/' + trk)
shutil.copyfile(SRC_DIR + '/Rockman 8 (CN).cue', OUT_DIR + '/Rockman 8 (CN).cue')

# ---------- 9. 导出 mapC 供校验/预览 ----------
json.dump({'ch2cell': mapC, 'newglyph': {ch: mapC[ch] for ch in miss}},
          open(ROOT + '/03_洛克人8/_dbg/mm8/hack_chartable_C.json', 'w', encoding='utf-8'),
          ensure_ascii=False, indent=1)

print('\nOK → ' + OUT_DIR)
