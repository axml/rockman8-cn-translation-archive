# -*- coding: utf-8 -*-
"""41_试验版0号_合成.py —— 洛克人8 阶段1：208格(实际170格)原地重排中文

流程:
  1. map     读压缩版译文 CSV → 字符→码位映射 (hack_chartable.json)
  2. font    simhei 渲染 170 汉字 + ▲ → 4bpp 字模, 补入 COMNCHAR/LABO 字库区
  3. text    重编码 STAGE00/LABO/10个STAGE 文本区 (指针表+块结构保留)
  4. preview 字库图鉴 + 对话渲染 QA 图
  5. image   写回原版镜像 + EDC/ECC → 成品_试验0/

用法: python 41_试验版0号_合成.py all
"""
import os, sys, json, csv, struct, shutil
import importlib.util as u

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(ROOT)
sys.path.insert(0, '99_公共/工具')

_spec = u.spec_from_file_location('sc', '99_公共/工具/35_文本区全盘扫描.py')
sc = u.module_from_spec(_spec); _spec.loader.exec_module(sc)

CSV_DIR = '03_洛克人8/翻译'
DBG = '03_洛克人8/_dbg'
OUT_DIR = os.environ.get('MM8_OUT', '03_洛克人8/成品_试验0')
ORIG_T1 = '03_洛克人8/原版/Rockman 8 - Metal Heroes (Japan) (Track 1).bin'
FONT_TTF = 'C:/Windows/Fonts/simhei.ttf'

# 文本区: 文件名 -> (区内偏移, 译文csv, 区容量上限=到下一数据)
REGIONS = {
    'STDATA/STAGE00.PAC': (0x26000, 'STAGE00_剧情与部件_译文_v2压缩.csv'),
    'STDATA/LABO.PAC':    (0x0e800, 'LABO_研究所_译文_v2压缩.csv'),
    'STDATA/STAGE01.PAC': (0x4e800, '@parts'),
    'STDATA/STAGE02.PAC': (0x1f000, '@parts'),
    'STDATA/STAGE02B.PAC':(0x3a000, '@parts'),
    'STDATA/STAGE03.PAC': (0x1d800, '@parts'),
    'STDATA/STAGE03B.PAC':(0x36800, '@parts'),
    'STDATA/STAGE04.PAC': (0x22800, '@parts'),
    'STDATA/STAGE04B.PAC':(0x29000, '@parts'),
    'STDATA/STAGE05.PAC': (0x27800, '@parts'),
    'STDATA/STAGE05B.PAC':(0x33000, '@parts'),
    'STDATA/STAGE06.PAC': (0x22800, '@parts'),
}
FONT_BASE = 0x2b000
CTRL_SEP = 0xfc
TERM = {0xbf, 0xc0, 0xc1, 0xc2, 0xc3}
# 固定映射(沿用原字形, 不重绘): 标点/字母/数字
FIXED = {'，': 0xbf, '！': 0xc1, '？': 0xc2, '…': 0xbd, '▼': 0xc3,
         '。': 0xc0,
         'B': 0xa1, 'O': 0xae, 'S': 0xb2,
         '３': 0x97, '４': 0x98, '５': 0x99,
         '3': 0x97, '4': 0x98, '5': 0x99,
         '　': 0x9e, ' ': 0x9e}
# ▲ 重绘到 ba(原↑); ▼ 用原 c3
SPECIAL_REDRAW = {'▲': 0xba}
MAPPED_PUNCT = {0xbf: '，', 0xc1: '！', 0xc2: '？', 0xc3: '▼', 0xba: '▲'}


def load_files():
    files = {n: (lba, sz) for n, lba, sz in sc.list_files()}
    bufs = {}
    for name in REGIONS:
        lba, sz = files[name]
        bufs[name] = bytearray(sc.read_at(sc.BIN, lba, sz))
    return files, bufs


# ---------- 1. 字格映射 ----------
def build_mapping():
    chars = {}
    for f in ('STAGE00_剧情与部件_译文_v2压缩.csv', 'LABO_研究所_译文_v2压缩.csv'):
        with open(os.path.join(CSV_DIR, f), encoding='utf-8-sig') as fh:
            for row in csv.DictReader(fh):
                for ch in row['中文']:
                    chars[ch] = chars.get(ch, 0) + 1
    han = [c for c in chars if 0x3400 <= ord(c) <= 0x9FFF]
    han.sort(key=lambda c: (-chars[c], c))
    # be(—) 假名长音符菜单常用, 不征用; bc(・・) 征用 → 恰好 170 格
    cells = list(range(0x01, 0x94)) + list(range(0xCA, 0xE0)) + [0xbc]
    if len(han) > len(cells):
        raise SystemExit('汉字 %d 超过可用格 %d' % (len(han), len(cells)))
    ch2cell = dict(FIXED)
    for ch, cell in zip(han, cells):
        ch2cell[ch] = cell
    for ch, cell in SPECIAL_REDRAW.items():
        ch2cell[ch] = cell
    cell2ch = {v: k for k, v in ch2cell.items()}
    out = {'_说明': '试验版0号字格映射(频序分格)', 'ch2cell': ch2cell, 'cell2ch': {'%02x' % k: v for k, v in cell2ch.items()}}
    os.makedirs(DBG, exist_ok=True)
    with open(os.path.join(DBG, 'mm8', 'hack_chartable.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print('[map] 汉字 %d 格, 固定 %d 项 → hack_chartable.json' % (len(han), len(FIXED) + len(SPECIAL_REDRAW)))
    return ch2cell


# ---------- 2. 字模渲染 ----------
# 2003汉化版/原版字形框实测: 列0-11(12px宽,右侧留4px字距), 行4/5-15(底对齐r15,顶部留4-5px行距)
# v5: 黑体缩放后 Zhang-Suen 1px 骨架细化 → 全 nib7 实笔, 笔画细不拥挤 (v4 黑体0.55阈值笔画2px实心=用户反馈太粗太挤)
# 1px 点阵风贴近原版; 细化后清理孤立点防杂点
GLYPH_W, GLYPH_H = 12, 12   # 字形占框
GLYPH_X0, GLYPH_Y1 = 0, 15  # 左起列0, 底对齐行15


def _zhang_suen_thin(img):
    """1px 骨架细化 (Zhang-Suen), 输入/输出 PIL L 图, 末尾清理孤立点"""
    from PIL import Image
    w, h = img.size
    p = [[1 if img.getpixel((x, y)) >= 128 else 0 for x in range(w)] for y in range(h)]

    def nb(y, x):
        return [p[y-1][x], p[y-1][x+1], p[y][x+1], p[y+1][x+1],
                p[y+1][x], p[y+1][x-1], p[y][x-1], p[y-1][x-1]]

    changed = True
    while changed:
        changed = False
        for step in (0, 1):
            rm = []
            for y in range(1, h - 1):
                for x in range(1, w - 1):
                    if not p[y][x]:
                        continue
                    n = nb(y, x)
                    B = sum(n)
                    if not (2 <= B <= 6):
                        continue
                    A = sum((n[k] == 0 and n[(k+1) % 8] == 1) for k in range(8))
                    if A != 1:
                        continue
                    if step == 0 and (n[0] * n[2] * n[4] or n[2] * n[4] * n[6]):
                        continue
                    if step == 1 and (n[0] * n[2] * n[6] or n[0] * n[4] * n[6]):
                        continue
                    rm.append((y, x))
            for y, x in rm:
                p[y][x] = 0
            if rm:
                changed = True
    # 清理孤立点: 8邻域全空的 1px 点
    for y in range(1, h - 1):
        for x in range(1, w - 1):
            if p[y][x] and sum(nb(y, x)) == 0:
                p[y][x] = 0
    out = Image.new('L', (w, h), 0)
    for y in range(h):
        for x in range(w):
            if p[y][x]:
                out.putpixel((x, y), 255)
    return out


def render_char(ch, thin=True):
    """simhei → 16x16 4bpp (8字节/行, 低半字节=左像素), 12x12框底对齐, 返回 16 行 bytes
       thin=True: Zhang-Suen 1px 细化(汉字用); 实心图形(▲)用 thin=False 保留填充"""
    from PIL import Image, ImageDraw, ImageFont
    SS = 8                                   # 超采样倍率
    big = GLYPH_W * SS                       # 96px 画布
    font = ImageFont.truetype(FONT_TTF, int(big * 0.98))
    img = Image.new('L', (big + 2 * SS, big + 2 * SS), 0)
    dr = ImageDraw.Draw(img)
    x0, y0, x1, y1 = font.getbbox(ch)
    dr.text((SS - x0, SS - y0), ch, font=font, fill=255)
    bb = img.getbbox()
    if bb is None:
        raise ValueError('空字形: %r' % ch)
    gw, gh = bb[2] - bb[0], bb[3] - bb[1]
    scale = min(GLYPH_W / gw, GLYPH_H / gh)
    w2, h2 = max(1, round(gw * scale)), max(1, round(gh * scale))
    small = img.crop(bb).resize((w2, h2), Image.LANCZOS)
    if thin:
        small = _zhang_suen_thin(small)      # 1px 骨架
    # 落位: 水平居中于12列, 底对齐行15
    px_x = GLYPH_X0 + (GLYPH_W - w2) // 2
    px_y = GLYPH_Y1 - h2 + 1
    cell = Image.new('L', (16, 16), 0)
    cell.paste(small, (px_x, px_y))
    px = cell.load()
    adj = set()
    if thin:
        # v7: 1px 骨架 nib7 + 右/下伴随 nib2(9c9c9c 亮灰) — 逐字模仿 2003 版结构
        # CLUT 实测(44号): nib1=cdcdcd nib2=9c9c9c nib3=7b7b7b nib4=5a5a5a nib5=393939深灰 nib6=181818近黑
        # v6 伴随用 nib5 深灰=粗糊; 2003版伴随以 nib1-3 淡灰为主 → 细且清晰
        sk = [[1 if px[x, y] >= 128 else 0 for x in range(16)] for y in range(16)]
        for y in range(16):
            for x in range(16):
                if sk[y][x]:
                    if x + 1 < 16 and not sk[y][x + 1] and px[x + 1, y] < 64:
                        adj.add((x + 1, y))
                    if y + 1 < 16 and not sk[y + 1][x] and px[x, y + 1] < 64:
                        adj.add((x, y + 1))
    rows = []
    n_solid = 0
    for r in range(16):
        b = bytearray(8)
        for x in range(16):
            cov = px[x, r] / 255.0
            if thin:
                nib = 7 if (x, r) not in adj and cov >= 0.5 else (2 if (x, r) in adj else 0)
            else:
                nib = 7 if cov >= 0.5 else 0  # 实心图形: 保留填充
            if nib:
                n_solid += 1
                # PSX 4bpp 标准: 低半字节=左像素
                if x % 2 == 0:
                    b[x // 2] |= nib
                else:
                    b[x // 2] |= nib << 4
        rows.append(bytes(b))
    if n_solid < 20:                         # 12x12 汉字 1px 骨架正常 30+ 像素, 过少=断笔/残字
        print('  [font] 警告: %r 实笔仅 %d px' % (ch, n_solid))
    return rows


def patch_font(bufs, ch2cell):
    """把新字模写进字库区。COMNCHAR@0x2b000; LABO 副本@0x39800(=0x2b000+0xE800, 已验证逐字节相同)"""
    redraw = {cell: ch for ch, cell in ch2cell.items() if (0x3400 <= ord(ch) <= 0x9FFF) or ch in SPECIAL_REDRAW}
    n = 0
    for name, fbase in (('STDATA/COMNCHAR.PAC', FONT_BASE), ('STDATA/LABO.PAC', 0x39800)):
        buf = bufs.get(name)
        if buf is None:
            files_all = {x: (l, s) for x, l, s in sc.list_files()}
            lba, sz = files_all[name]
            bufs[name] = bytearray(sc.read_at(sc.BIN, lba, sz))
            buf = bufs[name]
        for cell, ch in redraw.items():
            rows = render_char(ch, thin=(ch not in SPECIAL_REDRAW))
            band, c = cell // 16, cell % 16
            base = fbase + band * 0x800 + c * 8
            for r in range(16):
                buf[base + r * 128: base + r * 128 + 8] = rows[r]
                n += 1
    print('[font] 重绘 %d 格 x2 文件 (COMNCHAR@0x2b000, LABO@0x39800, 含▲)' % len(redraw))
    return redraw


# ---------- 3. 文本重编码 ----------
# ff 转义参数表(全盘统计+解码证据定案): code -> 参数字节数
#   01/02/06=0参  10(音效)/12/13/14(气泡类型)/15=1参; ff14 后常见的 00/fe 是独立等待/翻转控制码
FF_ARGS = {0x01: 0, 0x02: 0, 0x06: 0, 0x10: 1, 0x12: 1, 0x13: 1, 0x14: 1, 0x15: 1}
CTRL_BYTES = {0x00, 0xfc, 0xfd, 0xfe, 0xff}


def tokenize(buf, start, end):
    """→ [(kind, val, off)]
       ff   : val=bytes(ff+code+args)
       ctrl : val=bytes (fc/fd/fe/7e 单字节; 00 连串(含成对)=等待控制, 原样保留)
       punct: val=int   (终止标点 bf/c0/c1/c2/c3)
       text : val=bytes (单个 00 若后跟文本字节 = 假名あ, 作为文本)"""
    toks = []
    i = start
    while i < end:
        b = buf[i]
        if b == 0xff:
            if i + 1 >= end:
                raise SystemExit('ff 截断 @%#x' % i)
            code = buf[i + 1]
            na = FF_ARGS.get(code)
            if na is None:
                raise SystemExit('未知 ff 转义 ff %02x @%#x 上下文 %s' % (
                    code, i, ' '.join('%02x' % x for x in bytes(buf[max(start, i - 8):min(end, i + 8)]))))
            if i + 2 + na > end:
                raise SystemExit('ff %02x 参数截断 @%#x' % (code, i))
            toks.append(('ff', bytes(buf[i:i + 2 + na]), i))
            i += 2 + na
        elif b in (0xfc, 0xfd, 0xfe, 0x7e):
            toks.append(('ctrl', bytes([b]), i)); i += 1
        elif b == 0x00:
            j = i
            while j < end and buf[j] == 0:
                j += 1
            # 单 00 且后跟普通文本字节 → 假名あ (证据: ありがとう/あやしい/あたらしい 句首, のあるてきに 句中)
            if j - i == 1 and j < end and buf[j] not in CTRL_BYTES and buf[j] not in TERM:
                toks.append(('text', b'\x00', i))
            else:
                toks.append(('ctrl', bytes(buf[i:j]), i))
            i = j
        elif b in TERM:
            toks.append(('punct', b, i)); i += 1
        else:
            j = i
            while j < end and buf[j] not in CTRL_BYTES and buf[j] not in TERM:
                j += 1
            toks.append(('text', bytes(buf[i:j]), i))
            i = j
    return toks


def parse_region(buf, base, hard_end=None):
    """解析区 → (ptr列表, 块token列表, 区文本尾)"""
    n = buf[base] // 2
    ptrs = list(struct.unpack_from('<%dH' % n, buf, base))
    # 区文本尾 = 表尾之后的最后一个非零字节+1
    end = base + ptrs[0]
    last = end
    p = end
    limit = min(len(buf), hard_end or (base + 0x1000))
    while p < limit:
        if buf[p] != 0:
            last = p + 1
        p += 1
    blocks = []
    for i in range(n):
        s = base + ptrs[i]
        e = base + ptrs[i + 1] if i + 1 < n else last
        blocks.append(tokenize(buf, s, e))
    return ptrs, blocks, last


def encode_text(t, ch2cell):
    out = bytearray()
    for ch in t:
        c = ch2cell.get(ch)
        if c is None:
            raise KeyError('未映射字符: %r (U+%04X)' % (ch, ord(ch)))
        out.append(c)
    return bytes(out)


SFX_LOG = []


def emit_block(toks, trans, ch2cell, tag=''):
    """把一块 token 重写为新 token 列表。返回 (new_toks, 丢弃清单)。
       规则: ff/ctrl 原样保留(气泡/等待/速度全不动);
       有译文 run → 中文; 无译文 run → 语气词丢弃(校验)"""
    out = []
    dropped = []
    n = len(toks)
    k = 0
    while k < n:
        kind, val, off = toks[k]
        if kind == 'text':
            t = trans.get(off)
            if t is None:
                # 单00(あ) 无译文且下一 run 有译文 → 并入下段 (あ 在该段日文里)
                if (val == b'\x00' and k + 1 < n and toks[k + 1][0] == 'text'
                        and toks[k + 1][2] in trans):
                    k += 1
                    continue
                if not (len(val) <= 6 and all(x <= 0x94 for x in val)):
                    # 例外: ・・・(bc×n) → 单个 …(bd, 原字形)
                    if val and all(x == 0xbc for x in val):
                        out.append(('text', b'\xbd'))
                        k += 1
                        continue
                    raise SystemExit('%s 无译文且不像语气词 @%#x: %s' % (tag, off, val.hex()))
                dropped.append((off, val))
                k += 1
                continue
            if t:
                out.append(('text', encode_text(t, ch2cell)))
            # 吸收: (a) 00 本身带译文(句首あ) → 直接吞后续无译文 run
            #       (b) 译文 run 后跟 [单00 无译文][run 无译文]* → 并入
            j = k + 1
            if val == b'\x00':
                while j < n and toks[j][0] == 'text' and toks[j][2] not in trans:
                    j += 1
            else:
                while (j + 1 < n and toks[j][0] == 'text' and toks[j][1] == b'\x00'
                       and toks[j][2] not in trans and toks[j + 1][0] == 'text'
                       and toks[j + 1][2] not in trans):
                    j += 2
            # 标点去重: 译文末字符已含后续终止标点
            if j < n and toks[j][0] == 'punct' and t:
                p = toks[j][1]
                if MAPPED_PUNCT.get(p) == t[-1] or p == 0xc0:
                    j += 1
            k = j
            continue
        out.append((kind, val))
        k += 1
    return out, dropped


def serialize(toks):
    out = bytearray()
    for kind, val in toks:
        if kind == 'punct':
            out.append(val)
        else:
            out += val
    return bytes(out)


def rebuild_region(buf, base, trans, ch2cell, cap_end):
    """trans: {绝对偏移: 中文或''}  返回新区字节(覆盖 base..cap_end)"""
    ptrs, blocks, last = parse_region(buf, base, cap_end)
    new_blocks = []
    bad = 0
    for bi, toks in enumerate(blocks):
        ntoks, dropped = emit_block(toks, trans, ch2cell, tag='区@%#x 块%d' % (base, bi))
        so = [(k, bytes(v)) for k, v, o in toks if k in ('ff', 'ctrl')]
        sn = [(k, bytes(v)) for k, v in ntoks if k in ('ff', 'ctrl')]
        if so != sn:
            bad += 1
            print('  !! 区@%#x 块%d 控制骨架不一致! orig=%d new=%d' % (base, bi, len(so), len(sn)))
            for a, b2 in zip(so, sn):
                if a != b2:
                    print('     orig %s != new %s' % (a[1].hex(), b2[1].hex()))
                    break
        new_blocks.append(ntoks)
        SFX_LOG.extend((bi, o, v) for o, v in dropped)
    if not bad:
        print('  [骨架] 区@%#x: %d 块控制结构全部保留 ✓' % (base, len(blocks)))
    # 重组  (指针 = 区内绝对偏移, 必须含表长! 原版铁证: 表[1]=0x71=0x34+块0长0x3D)
    nptr = len(ptrs)
    body = bytearray()
    offsets = []
    for ntoks in new_blocks:
        offsets.append(len(body))
        body += serialize(ntoks)
    tbl = bytearray()
    tbl += struct.pack('<H', nptr * 2)
    for i in range(1, nptr):
        tbl += struct.pack('<H', offsets[i] + nptr * 2)
    region = tbl + body
    cap = cap_end - base
    if len(region) > cap:
        raise SystemExit('区 @%#x 超容量: %d > %d' % (base, len(region), cap))
    region += b'\x00' * (cap - len(region))
    # 终检: 用写出的表重新定位每块, 内容必须与发射结果逐字节一致
    chk = struct.unpack_from('<%dH' % nptr, region, 0)
    for i in range(nptr):
        s = chk[i]
        e = chk[i + 1] if i + 1 < nptr else len(region)
        want = serialize(new_blocks[i])
        got = bytes(region[s:min(s + len(want), e)] if i + 1 < nptr else region[s:s + len(want)])
        if got != want:
            raise SystemExit('区@%#x 块%d 表指针校验失败 (ptr=%#x)' % (base, i, s))
    # 校验: 区内每条非空译文都必须落到新文本流
    used = set()
    for bi, toks in enumerate(blocks):
        k = 0
        n = len(toks)
        while k < n:
            kind, val, off = toks[k]
            if kind == 'text' and trans.get(off) is not None:
                used.add(off)
                j = k + 1
                if val == b'\x00':
                    while j < n and toks[j][0] == 'text' and toks[j][2] not in trans:
                        j += 1
                else:
                    while (j + 1 < n and toks[j][0] == 'text' and toks[j][1] == b'\x00'
                           and toks[j][2] not in trans and toks[j + 1][0] == 'text'
                           and toks[j + 1][2] not in trans):
                        j += 2
                k = j
                continue
            k += 1
    missed = [(off, trans[off]) for off in sorted(trans)
              if base <= off < cap_end and trans[off] and off not in used]
    if missed:
        print('  !! 区@%#x 有 %d 条译文未落盘:' % (base, len(missed)))
        for off, t in missed[:20]:
            print('     @%#x %s' % (off, t))
    print('  区@%#x: %d 块, 新文本 %d B (容量 %d B)' % (base, nptr, len(body), cap))
    return region


def load_trans(csvfile):
    trans = {}
    with open(os.path.join(CSV_DIR, csvfile), encoding='utf-8-sig') as fh:
        for row in csv.DictReader(fh):
            off = int(row['偏移'], 16)
            trans[off] = row['中文']
    return trans


def ctrl_sig(toks):
    """块的控制骨架: 所有 ff/ctrl token 的字节 (气泡/等待/速度结构)"""
    return [(k, bytes(v)) for k, v, o in toks if k in ('ff', 'ctrl')]


def verify_region(buf_new, orig, base, cap_end, tag):
    """骨架校验已内置 rebuild_region(token 层对比), 此接口保留"""
    return True


def do_text(bufs, ch2cell):
    files_all = {n: (l, s) for n, l, s in sc.list_files()}
    # STAGE00
    lba, sz = files_all['STDATA/STAGE00.PAC']
    # 真实容量: 找文本区之后的下一个非零数据
    b = bufs['STDATA/STAGE00.PAC']
    p = 0x26000 + 0x900
    while p < len(b) and b[p] == 0:
        p += 1
    cap_end = min(p, 0x26000 + 0x1000)
    trans = load_trans('STAGE00_剧情与部件_译文_v2压缩.csv')
    orig00 = bytes(sc.read_at(sc.BIN, lba, sz))
    region00 = rebuild_region(b, 0x26000, trans, ch2cell, cap_end)
    b[0x26000:cap_end] = region00
    verify_region(b, orig00, 0x26000, cap_end, 'STAGE00')

    # LABO (容量到 0xf000)
    b = bufs['STDATA/LABO.PAC']
    origL = bytes(sc.read_at(sc.BIN, files_all['STDATA/LABO.PAC'][0], files_all['STDATA/LABO.PAC'][1]))
    trans = load_trans('LABO_研究所_译文_v2压缩.csv')
    region = rebuild_region(b, 0x0e800, trans, ch2cell, 0xf000)
    b[0x0e800:0xf000] = region
    verify_region(b, origL, 0x0e800, 0xf000, 'LABO')

    # 10个 STAGE: 移植 STAGE00 的部件说明块(块0-16)
    trans00 = load_trans('STAGE00_剧情与部件_译文_v2压缩.csv')
    optrs, oblocks, _ = parse_region(orig00, 0x26000, min(sz, 0x27000))
    parts_trans = []
    for bi in range(17):
        runs = [(off, trans00[off]) for kind, val, off in oblocks[bi]
                if kind == 'text' and trans00.get(off) is not None]
        parts_trans.append(runs)
    for name, (base, src) in REGIONS.items():
        if src != '@parts':
            continue
        b = bufs[name]
        p = base + 0x800
        while p < len(b) and b[p] == 0:
            p += 1
        cap_end = min(p, base + 0x1000)
        # 校验: 该文件部件说明块内容与 STAGE00 逐字节一致 (表长可不同: 17块 vs 26块)
        raw = bytes(sc.read_at(sc.BIN, files_all[name][0], files_all[name][1]))
        nblk_a = raw[base] // 2
        cont_a = raw[base + nblk_a * 2: base + nblk_a * 2 + 0x42E]
        cont_0 = orig00[0x26034:0x26034 + 0x42E]
        if cont_a != cont_0:
            raise SystemExit('%s 部件说明区与 STAGE00 不一致!' % name)
        # 构造新块
        new_body = bytearray()
        new_offs = []
        for bi in range(17):
            new_offs.append(len(new_body))
            tr = dict(parts_trans[bi])
            ntoks, dropped = emit_block(oblocks[bi], tr, ch2cell, tag='%s 块%d' % (name, bi))
            SFX_LOG.extend((name, o, v) for o, v in dropped)
            new_body += serialize(ntoks)
        tbl = struct.pack('<H', nblk_a * 2)
        for i in range(1, nblk_a):
            tbl += struct.pack('<H', new_offs[i] + nblk_a * 2)
        region = tbl + new_body
        if len(region) > cap_end - base:
            raise SystemExit('%s 超容量' % name)
        region += b'\x00' * (cap_end - base - len(region))
        # 终检: 表指针重定位逐块一致 (末块只比较到内容长度, 尾部是零填充)
        chk = struct.unpack_from('<%dH' % nblk_a, region, 0)
        for i in range(nblk_a):
            s = chk[i]
            e = chk[i + 1] if i + 1 < nblk_a else len(new_body) + nblk_a * 2
            want = bytes(new_body[new_offs[i]:new_offs[i + 1] if i + 1 < nblk_a else len(new_body)])
            if bytes(region[s:s + (e - s)]) != want:
                raise SystemExit('%s 块%d 表指针校验失败' % (name, i))
        b[base:cap_end] = region
        print('  %s: 部件说明已移植 (%d B)' % (name, len(new_body)))
    if SFX_LOG:
        print('  [丢弃清单] %d 段:' % len(SFX_LOG))
        for bi, off, val in SFX_LOG:
            print('    块%s @%#x %s' % (bi, off, ' '.join('%02x' % x for x in val)))
    return bufs


def _rebuild_tokens(toks, trans, ch2cell):
    return toks


# ---------- 4. QA 预览 ----------
def do_preview(bufs, ch2cell, redraw):
    from PIL import Image, ImageDraw
    if 'STDATA/COMNCHAR.PAC' not in bufs:
        files_all0 = {n: (l, s) for n, l, s in sc.list_files()}
        lba, sz = files_all0['STDATA/COMNCHAR.PAC']
        bufs['STDATA/COMNCHAR.PAC'] = bytearray(sc.read_at(sc.BIN, lba, sz))
    with open(os.path.join(DBG, 'mm8', 'hack_chartable.json'), encoding='utf-8') as f:
        cell2ch = {int(k, 16): v for k, v in json.load(f)['cell2ch'].items()}
    comn = bufs['STDATA/COMNCHAR.PAC']
    sc3 = 4
    cells = sorted(redraw) + [0xc3]
    cols = 16
    rows_n = (len(cells) + cols - 1) // cols
    img = Image.new('L', (cols * (16 * sc3 + 8) + 8, rows_n * (16 * sc3 + 24) + 8), 28)
    dr = ImageDraw.Draw(img)
    for i, cell in enumerate(cells):
        g = fl_glyph(comn, cell, sc3)
        x0 = 8 + (i % cols) * (16 * sc3 + 8)
        y0 = 8 + (i // cols) * (16 * sc3 + 24)
        img.paste(g, (x0, y0 + 14))
        dr.text((x0, y0), '%02x %s' % (cell, cell2ch.get(cell, '?')), fill=170)
    img.save(os.path.join(DBG, '字库图鉴_试验0.png'))
    print('[preview] 字库图鉴_试验0.png (%d 格)' % len(cells))
    # 对话渲染
    import io as _io
    def render_lines(buf, base, end, path, title):
        toks = tokenize(buf, base, end)
        lines = [[]]
        for kind, val, off in toks:
            if kind == 'text':
                lines[-1] += [(b, cell2ch.get(b, '<%02X>' % b)) for b in val]
            elif kind == 'ctrl' and val == b'\xfc':
                lines.append([])
            elif kind == 'punct':
                lines[-1].append((val, MAPPED_PUNCT.get(val, '?')))
        lines = [l for l in lines if l]
        SC = 3
        W = 16 * 22 * SC + 20
        H = (len(lines) + 2) * (16 * SC + 6) + 30
        img = Image.new('L', (W, H), 250)
        dr = ImageDraw.Draw(img)
        dr.text((6, 4), title, fill=0)
        for li, l in enumerate(lines):
            x = 10
            y = 24 + li * (16 * SC + 6)
            for cell, ch in l:
                g = fl_glyph(comn, cell, SC, invert=True)
                img.paste(g, (x, y))
                x += 16 * SC + 2
        img.save(path)
        print('[preview]', os.path.basename(path), '(%d 行)' % len(lines))
    b = bufs['STDATA/STAGE00.PAC']
    render_lines(b, 0x26000, 0x26000 + 900, os.path.join(DBG, '对话预览_试验0_部件说明.png'), 'STAGE00 部件说明(前900B)')
    render_lines(b, 0x26460, 0x26460 + 990, os.path.join(DBG, '对话预览_试验0_开场剧情.png'), 'STAGE00 开场剧情')
    render_lines(bufs['STDATA/LABO.PAC'], 0x0e800, 0x0e800 + 700, os.path.join(DBG, '对话预览_试验0_研究所.png'), 'LABO 研究所')


def fl_glyph(buf, idx, scale, invert=False):
    from PIL import Image
    band, cell = idx // 16, idx % 16
    base = FONT_BASE + band * 0x800 + cell * 8
    img = Image.new('L', (16, 16), 0)
    px = img.load()
    for r in range(16):
        row = buf[base + r * 128: base + r * 128 + 8]
        for x in range(16):
            bb = row[x // 2]
            nib = bb & 0xf if x % 2 == 0 else (bb >> 4) & 0xf  # PSX 4bpp: 低半字节=左像素
            v = min(255, nib * 36)
            px[x, r] = 255 - v if invert else v
    if scale > 1:
        img = img.resize((16 * scale, 16 * scale), Image.NEAREST)
    return img


# ---------- 5. 镜像合成 ----------
def do_image(bufs, files_all):
    _spec31 = u.spec_from_file_location('ps1sector', '99_公共/工具/31_PS1扇区校验.py')
    ps1 = u.module_from_spec(_spec31); _spec31.loader.exec_module(ps1)
    os.makedirs(OUT_DIR, exist_ok=True)
    out_t1 = os.path.join(OUT_DIR, 'Rockman 8 (CN) (Track 1).bin')
    shutil.copyfile(ORIG_T1, out_t1)
    SEC, USER = 2352, 24
    edited = set()
    with open(out_t1, 'r+b') as out:
        for name, buf in bufs.items():
            if name not in REGIONS and name not in ('STDATA/COMNCHAR.PAC', 'STDATA/LABO.PAC'):
                continue
            lba, sz = files_all[name]
            # 只写有改动的扇区
            orig = sc.read_at(sc.BIN, lba, sz)
            for i in range(0, sz, 2048):
                chunk_new = bytes(buf[i:i + 2048])
                chunk_old = orig[i:i + 2048]
                if chunk_new != chunk_old:
                    sec = lba + i // 2048
                    out.seek(sec * SEC + USER)
                    out.write(chunk_new)
                    edited.add(sec)
        print('[image] 改写扇区 %d 个' % len(edited))
        fixed = 0
        for sec in sorted(edited):
            out.seek(sec * SEC)
            s = bytearray(out.read(SEC))
            if s[15] != 2 or (s[18] & 0x20):
                print('  ! 扇区 %d 非 form1, 跳过' % sec)
                continue
            ps1.fix_sector(s)
            out.seek(sec * SEC)
            out.write(bytes(s))
            fixed += 1
    print('[image] EDC/ECC 重算 %d 扇区' % fixed)
    # 音轨 + cue
    for i, t in enumerate(['Rockman 8 - Metal Heroes (Japan) (Track 2).bin',
                           'Rockman 8 - Metal Heroes (Japan) (Track 3).bin',
                           'Rockman 8 - Metal Heroes (Japan) (Track 4).bin'], start=2):
        shutil.copyfile('03_洛克人8/原版/' + t, os.path.join(OUT_DIR, 'Rockman 8 (CN) (Track %d).bin' % i))
    cue = '''FILE "Rockman 8 (CN) (Track 1).bin" BINARY
  TRACK 01 MODE2/2352
    INDEX 01 00:00:00
FILE "Rockman 8 (CN) (Track 2).bin" BINARY
  TRACK 02 AUDIO
    INDEX 00 00:02:00
    INDEX 01 00:02:00
FILE "Rockman 8 (CN) (Track 3).bin" BINARY
  TRACK 03 AUDIO
    INDEX 00 00:02:00
    INDEX 01 00:02:00
FILE "Rockman 8 (CN) (Track 4).bin" BINARY
  TRACK 04 AUDIO
    INDEX 00 00:02:00
    INDEX 01 00:02:00
'''
    open(os.path.join(OUT_DIR, 'Rockman 8 (CN).cue'), 'w', encoding='ascii', newline='\r\n').write(cue)
    print('[image] 完成 →', OUT_DIR)


def main():
    step = sys.argv[1] if len(sys.argv) > 1 else 'all'
    files_all, bufs = load_files()
    ch2cell = build_mapping()
    redraw = None
    if step in ('font', 'all'):
        redraw = patch_font(bufs, ch2cell)
    if step in ('text', 'all'):
        do_text(bufs, ch2cell)
    if step in ('preview', 'all'):
        if redraw is None:
            redraw = {cell: ch for ch, cell in ch2cell.items() if 0x3400 <= ord(ch) <= 0x9FFF or ch in SPECIAL_REDRAW}
        do_preview(bufs, ch2cell, redraw)
    if step in ('image', 'all'):
        do_image(bufs, files_all)
    print('OK step=%s' % step)


if __name__ == '__main__':
    main()
