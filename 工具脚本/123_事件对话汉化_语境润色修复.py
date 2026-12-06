#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""123_事件对话汉化_语境润色修复.py —— v14：全对话顶格显示

2026-11-22 10:01 / 10:02 实机：用户反馈「你」前面有空格，要求顶格。

★★ 真正根因（推翻 v11~v13 的「首格保留位」判断）：
  原版段18 = `00 fc 04 1e 03 22 2b 0f 0b 18 34 42 1e 2c fc ...`
  偏移 0 的单 00 属于【等待串】（与段17 尾 00 相连），引擎会消费掉：
  不渲染、不占显示格。它【不是】一个文字格。
  v11/v12/v13 的行级重建把它算进了「可写字节池」，于是：
    v11 首格写 0x10「你」→ 破坏等待串 → 短横杠（23:11 实机）
    v12 首格写 0xd3「你」→ 破坏等待串 → 整格空白（23:35 实机）
    v13 首格写 0x9e 全角空格 → 多占一格 → 行首缩进（10:01/10:02 实机）
  v13 里另外 32 行原版首字节不是 00 的普通文字格，顶格写译文实机全部正常，
  用户从未报这些行首字消失 —— 证明【顶格本来就没问题】，坑只在 00 这一格。

★ v14 两条改动：
  1. 原版首字节 == 0x00 的行：该字节【从可写池剔除、原样保留 0x00】，
     译文从下一格连续写。等待位被引擎消费 → 文字落在视觉第一格 = 顶格。
     同时把 0x00 字模画成全空白（保险：万一渲染也不冒出假名「あ」）。
  2. 取消「译文首字是『你』就留保留位」这条过度规则：段17行2(原=06)、
     段20行1(原=38) 是普通文字格，v11 实机已证明顶格写 0x10「你」正常。
  结果：44 行全部无行首空格；段长/指针表/控制符值与绝对偏移/译文一字不动。

★ 硬规矩：FF/FC/FD/FE/7E/连续00 控制符值+绝对偏移 100% 不动；
  00 等待位恢复原版值（比 v13 更贴近源盘）；一行只装一行不借字节；
  富余 0x9e 空格只补句尾；译空且只剩独立标点的页整行留白；
  段长、31 段指针表、段0前缀逐字节不变；译文一字不删不改写。

用法: MM8_OUT=<目录> python 123_事件对话汉化_语境润色修复.py
"""
import os, sys, json, struct, shutil, importlib.util as u, io, contextlib

ROOT = 'C:/Users/axmls/WorkBuddy/汉化'
os.chdir(ROOT); sys.path.insert(0, ROOT + '/99_公共/工具')

OUT_DIR = os.environ.get('MM8_OUT', ROOT + '/03_洛克人8/成品_事件对话测试v15')
SRC_DIR = os.environ.get('MM8_SRC', ROOT + '/03_洛克人8/成品_动画字幕版')
T1 = 'Rockman 8 (CN) (Track 1).bin'
SRC = SRC_DIR + '/' + T1
DIALOG_SEC, USER_OFF, SEC = 171977, 24, 2352
FONT_BASE, FONT_LEN = 0x2b000, 0x7000
SPACE = 0x9e
TRANS_SEGS = range(15, 30)
TERM_CODES = {0xbf, 0xc0, 0xc1, 0xc2, 0xc3}
MAPPED_PUNCT = {0xbf: '，', 0xc0: '♪', 0xc1: '！', 0xc2: '？', 0xc3: '▼'}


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
font105 = loadmod('font105', ROOT + '/99_公共/工具/105_统一字模全量替换.py')
split = loadmod('split', ROOT + '/03_洛克人8/_dbg/split_dialogue.py', quiet=True)
TRANS = loadmod('tr', ROOT + '/03_洛克人8/_dbg/stage5_translation_v15.py').TRANS

# ---------- 码表（与 v13 完全一致，保证所有已验证码位不变） ----------
A = json.load(open(ROOT + '/03_洛克人8/_dbg/mm8/hack_chartable_A.json', encoding='utf-8'))['ch2cell']
mapC = dict(A)
SYMBOL = {'·': 0xbc, '（': 0xc7, '）': 0xc8, '↓': 0xbb, '↑': None,
          '！': 0xc1, '？': 0xc2, '，': 0xbf, '♪': 0xc0, '…': 0xbd, '▼': 0xc3}
for ch, code in SYMBOL.items():
    if code is not None and ch not in mapC:
        mapC[ch] = code

miss = []
for k, txt in TRANS.items():
    if not isinstance(txt, str):
        continue
    for ch in txt:
        if ch in (' ', '\x00BLANK'):
            continue
        if ch not in mapC and ch not in miss:
            miss.append(ch)
if '↑' not in miss:
    miss.append('↑')
assert mapC.get('你') == 0x10, '「你」应保持 0x10（v10 实机验证可用码位）'
CONTROL = {0x00, 0x7e, 0xfc, 0xfd, 0xfe, 0xff}
with open(SRC, 'rb') as f:
    f.seek(DIALOG_SEC * SEC + USER_OFF)
    d0 = f.read(2048)
_n0 = d0[0] // 2
_p0 = list(struct.unpack_from('<%dH' % _n0, d0, 0))
_T0 = _n0 * 2
dialogue_used = set()
for _i in range(_n0):
    _st = _T0 + _p0[_i]
    _en = _T0 + _p0[_i + 1] if _i + 1 < _n0 else 0
    if _en > _st:
        dialogue_used.update(d0[_st:_en])
used = set(mapC.values()) | CONTROL | dialogue_used | {SPACE}
free = [c for c in range(0x74, 0xe0) if c not in used]
assert len(free) >= len(miss), '空闲格不足 需%d 有%d' % (len(miss), len(free))
for ch, cell in zip(miss, free[:len(miss)]):
    mapC[ch] = cell
print('[mapC] 补绘 %d 字；「你」= %02x（与 v13 一致）' % (len(miss), mapC['你']))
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
    f.seek(DIALOG_SEC * SEC + USER_OFF)
    dsec = bytearray(f.read(2048))
nptr = dsec[0] // 2
ptrs = list(struct.unpack_from('<%dH' % nptr, dsec, 0))
TBL_END = nptr * 2
assert TBL_END == 0x3e


def seg_span(i):
    st = TBL_END + ptrs[i]
    if i + 1 < nptr:
        return st, TBL_END + ptrs[i + 1]
    en = st
    while en < 2048 and dsec[en:en + 4] != b'\x00\x00\x00\x00':
        en += 1
    return st, en


def ctl_positions(buf):
    """真控制符：FF/FFUNK/CTRL(fc fd fe 7e) / 连续00等待串。单00 不在此列。"""
    return [(o, bytes(v)) for k, v, o in split.tokenize(buf)
            if k in ('FF', 'FFUNK', 'CTRL') or (k == 'ZERO' and len(v) >= 2)]


def rebuild(raw, i, report, zero_ok):
    toks = split.tokenize(raw)
    lines, cur, ai, last = [], None, 0, ''

    for k, v, o in toks:
        if k in ('TEXT', 'TERM') or (k == 'ZERO' and len(v) == 1):
            if cur is None:
                cur = {'pos': [], 'want': bytearray(), 'has_text': False,
                       'items': [], 'orig_first': raw[o]}
            cur['pos'].extend(range(o, o + len(v)))
            if k == 'TEXT':
                t = TRANS.get((i, o))
                w = v if t is None else encode(t)
                cur['want'] += w
                if any(x not in TERM_CODES for x in w):
                    cur['has_text'] = True
                cur['items'].append(disp(w) if t is not None else '[原]' + disp(w))
                last = t[-1] if t else ''
            elif k == 'TERM':
                if last == MAPPED_PUNCT.get(v[0]):
                    cur['items'].append('(去重%s)' % MAPPED_PUNCT.get(v[0], ''))
                else:
                    cur['want'] += v
                    cur['items'].append(MAPPED_PUNCT.get(v[0], '<%02x>' % v[0]))
                last = MAPPED_PUNCT.get(v[0], '')
            else:  # 单00 假名「あ」位 —— v14 若为行首则视为等待串，不再当文字格
                t = TRANS.get((i, 'A', ai), '')
                ai += 1
                if t:
                    cur['want'] += encode(t)
                    cur['has_text'] = True
                    cur['items'].append('[A]' + t)
                else:
                    cur['items'].append('[A空]')
                last = t[-1] if t else ''
        else:
            # 行边界：连续00等待串 / FE / 7E；FC/FD/FF 属行内控制，不切行
            if (k == 'ZERO' and len(v) >= 2) or (k == 'CTRL' and v[0] in (0xfe, 0x7e)):
                if cur is not None:
                    lines.append(cur)
                    cur = None
    if cur is not None:
        lines.append(cur)

    new = bytearray(raw)
    line_checks = []
    for li, L in enumerate(lines):
        w = bytearray(L['want'])
        # 规则A：整行没有文字、只剩原版独立标点 → 整行留白
        if not L['has_text'] and w and all(x in TERM_CODES for x in w):
            report.append('  段%02d 行%d 孤立标点行 %s -> 整行留白' % (i, li, disp(w)))
            w.clear()
        # ★ v14 规则C：原版首字节 == 00 的等待位，原样保留并从可写池剔除。
        #   引擎消费它不渲染不占格 → 译文从下一格写即视觉顶格。
        pos = L['pos']
        if L['orig_first'] == 0 and len(pos) >= 1:
            new[pos[0]] = 0x00
            zero_ok.add((i, pos[0]))
            pos = pos[1:]
            report.append('  段%02d 行%d ★等待位 00 原样保留(不占显示格)，译文顶格从第2字节' % (i, li))
        # 规则B：超长且末尾是独立标点 → 该标点格改句尾留白（文字一字不动）
        while len(w) > len(pos) and w[-1] in TERM_CODES:
            report.append('  段%02d 行%d 超长%d，末尾独立标点「%s」改句尾留白'
                          % (i, li, len(w) - len(pos), disp(w[-1:])))
            w.pop()
        if len(w) > len(pos):
            raise SystemExit('段%02d 行%d 仍超长 %d>%d：%s（需调整译文分配，禁止删字）'
                             % (i, li, len(w), len(pos), disp(w)))
        if w and pos and w[0] == SPACE:
            raise SystemExit('段%02d 行%d 译文首字是空格' % (i, li))
        for p, b in zip(pos, w):
            new[p] = b
        for p in pos[len(w):]:
            new[p] = SPACE
        line_checks.append((li, pos[0] if pos else None, bool(w)))
        report.append('  段%02d 行%d cap=%-2d %-24s %s'
                      % (i, li, len(pos), disp(w), ' '.join(L['items'])))
    assert len(new) == len(raw)
    a, b = ctl_positions(raw), ctl_positions(bytes(new))
    assert a == b, '段%02d 控制符被改动！\n orig=%s\n new =%s' % (i, a[:6], b[:6])
    ctl_offs = {o for o, v in a for o in range(o, o + len(v))}
    local_zero = {p for (j, p) in zero_ok if j == i}
    assert all(x != 0 for p, x in enumerate(new) if p not in ctl_offs and p not in local_zero), \
        '段%02d 仍有单00假名残留' % i
    # ★ v14 硬检查：写了译文文字的行，其【可写池首格 = 视觉首格】不得是 0x9e 空格。
    #   等待位行 pos 已剔除首字节 0x00，故 pos[0] 即视觉第一格。
    #   整行留白页（译空 / 仅孤立标点）合法，不在此检查范围。
    for li, p0, has_w in line_checks:
        if has_w and p0 is not None:
            assert new[p0] != SPACE, '段%02d 行%d 视觉首格仍是空格' % (i, li)
    return bytes(new)


# ---------- 重建段15~29 ----------
region = bytearray(dsec)
report, zero_ok = [], set()
for i in TRANS_SEGS:
    st, en = seg_span(i)
    region[st:en] = rebuild(bytes(dsec[st:en]), i, report, zero_ok)
assert bytes(region[:TBL_END]) == bytes(dsec[:TBL_END]), '指针表被改动'
SEG0_START = TBL_END + ptrs[0]
assert bytes(region[TBL_END:SEG0_START]) == bytes(dsec[TBL_END:SEG0_START]), '段0前缀被改'
assert len(region) == 2048
for i in range(nptr):
    st, en = seg_span(i)
    assert ctl_positions(bytes(dsec[st:en])) == ctl_positions(bytes(region[st:en])), \
        '段%02d 控制符绝对布局变化' % i
print('[check] 31 段控制符【值+绝对偏移】一致 ✓ 指针表/段0前缀一致 ✓ 等待位 %d 处原样保留' % len(zero_ok))

with open(ROOT + '/03_洛克人8/_dbg/v15_行级报告.txt', 'w', encoding='utf-8') as f:
    f.write('v15 行级重建报告（顶格显示：00 等待位原样保留、不再填 0x9e；_ = 句尾留白）\n')
    f.write('「你」码位 %02x；★ = 等待位行\n' % mapC['你'])
    f.write('\n'.join(report) + '\n')
print('[report] → _dbg/v15_行级报告.txt （%d 行）' % len(report))

# ---------- 字模补绘：miss 字 + 0x00 格改全空白（防假名「あ」冒头） ----------
font = bytearray(comn[FONT_BASE:FONT_BASE + FONT_LEN])
for ch in miss:
    font105.set_cell(font, mapC[ch], cache[ch])
font105.set_cell(font, 0x00, bytes(128))
comn[FONT_BASE:FONT_BASE + FONT_LEN] = font

# ---------- 写盘 ----------
os.makedirs(OUT_DIR, exist_ok=True)
out_t1 = OUT_DIR + '/' + T1
shutil.copyfile(SRC, out_t1)
patches = {DIALOG_SEC: bytearray(region)}
orig_comn = bytearray(sc.read_at(SRC, comn_lba, comn_sz))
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
json.dump({'ch2cell': mapC, 'newglyph': {ch: mapC[ch] for ch in miss}},
          open(ROOT + '/03_洛克人8/_dbg/mm8/hack_chartable_G.json', 'w', encoding='utf-8'),
          ensure_ascii=False, indent=1)
print('OK → ' + OUT_DIR)
