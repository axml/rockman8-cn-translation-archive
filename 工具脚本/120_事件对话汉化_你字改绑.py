#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""120_事件对话汉化_你字改绑.py —— v12：修 23:11 实机「你」变横杠

★ v11 行级顶格骨架 100% 保留（控制符值+绝对偏移、段长、指针表、译文一字不动）。
★ 唯一改动：把「你」从 0x10 改绑到补绘空闲格。
   取证：0x10 在原版是平假名「ち」码位，也是引擎 ff 10(音效) 指令码；
   23:11 实机放大图显示段18 行首 0x10 渲染成一条短横杠，而 v10 把 0x10
   放在 fc 之后时「你」显示正常，说明 0x10 在【段首/行首】走了另一条渲染路径。
   v11 盘 COMNCHAR@0x10 字模确为标准「你」，字模本身没问题，故不动字模数据，
   只换码位；新码位落在已实机验证可正常显示汉字的补绘区(0x74~0xdf)。
   改绑是全局的 → 段17行2 / 段18行0 / 段20行1 三处行首「你」一次全修。

---- 以下为 v11 原始取证结论（保留）----

★★ 22:46 两张实机截图的取证结论：
  图1「等一下」与「你到底是什么人！？」两行重叠：
      118 号把译文超长的 1 字节从【紧随的连续00等待串】里扣掉，
      双00 被吃成单00 → 换行/清屏控制失效 → 两行画到一起。
      （段17/19/25 各有一处 +1 超长，段19、段25 也会犯同样的病）
  图2「句首缩进 + 第二行只剩一个！」：
      行首译空的假名块留了 1 个 0x9E 空格 → 文字右移一格；
      被译空的「するのか！」页还留着原版独立 TERM「！」→ 断行。

★ 本版硬规矩（比 v10 更严）：
  1. 所有 FF / FC / FD / FE / 7E / 连续00 控制符：字节值与绝对偏移
     【100% 不动】，一个字节都不借、不扣、不移位；
  2. 只重写非控制符字节。按「行」(连续00 / FE / 7E 分隔) 把该行
     所有可写字节当成一个池：译文连续写进池首 → 文字顶格；
     富余一律补 0x9E 到池尾 → 空格只在句尾，绝无字间/句首空格；
  3. 一行只装一行，绝不跨行借字节 → 杜绝半句换行；
  4. 译空且无文字的行整体留白 → 不再出现孤立标点行；
  5. 段长、指针表、段0前缀逐字节不变；译文文字一字不删。

用法: MM8_OUT=<目录> python 119_...py
"""
import os, sys, json, struct, shutil, importlib.util as u, io, contextlib
ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
os.chdir(ROOT); sys.path.insert(0, '99_公共/工具')

OUT_DIR = os.environ.get('MM8_OUT', ROOT + '/03_洛克人8/成品_事件对话测试v12')
SRC_DIR = os.environ.get('MM8_SRC', ROOT + '/03_洛克人8/成品_动画字幕版')
T1 = 'Rockman 8 (CN) (Track 1).bin'; SRC = SRC_DIR + '/' + T1
DIALOG_SEC, USER_OFF, SEC = 171977, 24, 2352
FONT_BASE, FONT_LEN = 0x2b000, 0x7000
SPACE = 0x9e
TRANS_SEGS = range(15, 30)
TERM_CODES = {0xbf, 0xc0, 0xc1, 0xc2, 0xc3}
PUNCT = {0xbf: '，', 0xc0: '♪', 0xc1: '！', 0xc2: '？', 0xc3: '▼'}

def loadmod(name, path, quiet=False):
    sp = u.spec_from_file_location(name, path); m = u.module_from_spec(sp)
    if quiet:
        with contextlib.redirect_stdout(io.StringIO()): sp.loader.exec_module(m)
    else: sp.loader.exec_module(m)
    return m

sc = loadmod('sc', ROOT + '/99_公共/工具/35_文本区全盘扫描.py')
ps1 = loadmod('ps1', ROOT + '/99_公共/工具/31_PS1扇区校验.py')
font105 = loadmod('font105', ROOT + '/99_公共/工具/105_统一字模全量替换.py')
split = loadmod('split', ROOT + '/03_洛克人8/_dbg/split_dialogue.py', quiet=True)
TRANS = loadmod('tr', ROOT + '/03_洛克人8/_dbg/stage5_translation_v12.py').TRANS

# ---------- 码表 ----------
A = json.load(open(ROOT + '/03_洛克人8/_dbg/mm8/hack_chartable_A.json', encoding='utf-8'))['ch2cell']
mapC = dict(A)
SYMBOL = {'·': 0xbc, '（': 0xc7, '）': 0xc8, '↓': 0xbb, '↑': None,
          '！': 0xc1, '？': 0xc2, '，': 0xbf, '♪': 0xc0, '…': 0xbd, '▼': 0xc3}
for ch, code in SYMBOL.items():
    if code is not None and ch not in mapC: mapC[ch] = code
MAPPED_PUNCT = {0xbf: '，', 0xc0: '♪', 0xc1: '！', 0xc2: '？', 0xc3: '▼'}

miss = []
for k, txt in TRANS.items():
    if not isinstance(txt, str): continue
    for ch in txt:
        if ch in (' ', '\x00BLANK'): continue
        if ch not in mapC and ch not in miss: miss.append(ch)
if '↑' not in miss: miss.append('↑')
# ★ v12 唯一改动：强制把「你」挪出 0x10（原版假名ち / ff 10 音效指令码）。
#   追加在 miss 末尾 → 其余 54 个补绘字的码位一个都不变，避免打乱已验证布局。
FORCE_REMAP = ['你']
for ch in FORCE_REMAP:
    if ch not in miss: miss.append(ch)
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
assert mapC['你'] != 0x10, '「你」改绑失败'
print('[v12] 「你」 0x10 -> %02x（段首横杠修复），其余码位不变' % mapC['你'])
cache = {ch: b''.join(font105.render_char(ch)) for ch in miss}
back = {v: k for k, v in mapC.items()}

def encode(txt):
    return bytes(SPACE if ch == ' ' else mapC[ch] for ch in txt)

def disp(bs):
    return ''.join('_' if x == SPACE else back.get(x, '<%02x>' % x) for x in bs)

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

def ctl_positions(buf):
    """真控制符：FF/FFUNK/CTRL(fc fd fe 7e) / 连续00等待串。单00假名不算。"""
    return [(o, bytes(v)) for k, v, o in split.tokenize(buf)
            if k in ('FF', 'FFUNK', 'CTRL') or (k == 'ZERO' and len(v) >= 2)]

def rebuild(raw, i, report):
    toks = split.tokenize(raw)
    lines, cur, ai, last = [], None, 0, ''
    def newline():
        return {'cap': 0, 'pos': [], 'want': bytearray(), 'has_text': False, 'items': []}
    for k, v, o in toks:
        if k in ('TEXT', 'TERM') or (k == 'ZERO' and len(v) == 1):
            if cur is None: cur = newline()
            cur['cap'] += len(v); cur['pos'].extend(range(o, o + len(v)))
            if k == 'TEXT':
                t = TRANS.get((i, o))
                w = v if t is None else encode(t)
                cur['want'] += w
                if any(x not in TERM_CODES for x in w): cur['has_text'] = True
                cur['items'].append(disp(w) if t is not None else '[原]' + disp(w))
                last = t[-1] if t else ''
            elif k == 'TERM':
                if last == MAPPED_PUNCT.get(v[0]):
                    cur['items'].append('(去重%s)' % MAPPED_PUNCT.get(v[0], ''))
                else:
                    cur['want'] += v; cur['items'].append(MAPPED_PUNCT.get(v[0], '<%02x>' % v[0]))
                last = MAPPED_PUNCT.get(v[0], '')
            else:                                   # 单00 假名「あ」
                t = TRANS.get((i, 'A', ai), ''); ai += 1
                if t:
                    cur['want'] += encode(t); cur['has_text'] = True
                    cur['items'].append('[A]' + t)
                else:
                    cur['items'].append('[A空]')
                last = t[-1] if t else ''
        else:
            # 行边界：连续00等待串 / FE / 7E；FC/FD/FF 属行内控制，不切行
            if (k == 'ZERO' and len(v) >= 2) or (k == 'CTRL' and v[0] in (0xfe, 0x7e)):
                if cur is not None: lines.append(cur); cur = None
    if cur is not None: lines.append(cur)

    new = bytearray(raw)
    for li, L in enumerate(lines):
        w = bytearray(L['want'])
        # 规则A：整行没有文字、只剩原版独立标点 → 整行留白（消除孤立标点行）
        if not L['has_text'] and w and all(x in TERM_CODES for x in w):
            report.append('  段%02d 行%d 孤立标点行 %s -> 整行留白' % (i, li, disp(w)))
            w.clear()
        # 规则B：超长且末尾是独立标点 → 该标点格改句尾留白（文字一字不动）
        while len(w) > L['cap'] and w[-1] in TERM_CODES:
            report.append('  段%02d 行%d 超长%d，末尾独立标点「%s」改句尾留白'
                          % (i, li, len(w) - L['cap'], disp(w[-1:])))
            w.pop()
        if len(w) > L['cap']:
            raise SystemExit('段%02d 行%d 仍超长 %d>%d：%s（需调整译文分配，禁止删字）'
                             % (i, li, len(w), L['cap'], disp(w)))
        for p, b in zip(L['pos'], w): new[p] = b
        for p in L['pos'][len(w):]: new[p] = SPACE
        report.append('  段%02d 行%d cap=%-2d %-24s %s' %
                      (i, li, L['cap'], disp(w), ' '.join(L['items'])))
    assert len(new) == len(raw)
    # ★最硬校验：所有真控制符的值与绝对偏移逐字节不变
    a, b = ctl_positions(raw), ctl_positions(bytes(new))
    assert a == b, '段%02d 控制符被改动！\n orig=%s\n new =%s' % (i, a[:6], b[:6])
    # 假名残留：非控制位置不得再出现 00
    ctl_offs = {o for o, v in a for o in range(o, o + len(v))}
    assert all(x != 0 for p, x in enumerate(new) if p not in ctl_offs), '段%02d 仍有单00假名残留' % i
    return bytes(new)

# ---------- 重建段15~29 ----------
region = bytearray(dsec)
report = []
for i in TRANS_SEGS:
    st, en = seg_span(i)
    region[st:en] = rebuild(bytes(dsec[st:en]), i, report)
assert bytes(region[:TBL_END]) == bytes(dsec[:TBL_END]), '指针表被改动'
SEG0_START = TBL_END + ptrs[0]
assert bytes(region[TBL_END:SEG0_START]) == bytes(dsec[TBL_END:SEG0_START]), '段0前缀被改'
assert len(region) == 2048
# 全段控制符绝对布局复核（含未改的段0~14 / 段30）
for i in range(nptr):
    st, en = seg_span(i)
    assert ctl_positions(bytes(dsec[st:en])) == ctl_positions(bytes(region[st:en])), \
        '段%d 控制符绝对布局变化' % i
print('[check] 31 段真控制符【值+绝对偏移】逐字节一致 ✓ 指针表/段0前缀一致 ✓')

with open(ROOT + '/03_洛克人8/_dbg/v12_行级报告.txt', 'w', encoding='utf-8') as f:
    f.write('v12 行级重建报告（v11 骨架 + 「你」改绑；_ = 句尾留白空格）\n')
    f.write('「你」码位 0x10 -> %02x\n' % mapC['你'])
    f.write('\n'.join(report) + '\n')
print('[report] 行级报告 → _dbg/v12_行级报告.txt （%d 行）' % len(report))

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
          open(ROOT + '/03_洛克人8/_dbg/mm8/hack_chartable_D.json', 'w', encoding='utf-8'),
          ensure_ascii=False, indent=1)
print('OK → ' + OUT_DIR)
