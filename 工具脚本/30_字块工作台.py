# -*- coding: utf-8 -*-
"""
30_字块工作台.py —— 清单驱动的字块汉化流水线（第 2 版：多容器 + 8bpp）

    清单(CSV) ─► 逐块自动改字 ─► 审阅图(绝不写盘) ─► 写回镜像 ─► 回读验证

清单文件：02_双界仪/07_试验版/字块清单.csv
    列：容器,块号,类型,译文,备注
      容器 = DTPAC.PAC 内的条目名（STAT / TLP0 / MAPT / CC0 ...）
      块号 = 该容器内的子块 id
      类型 = vbar   竖排条（石碑类，4bpp）
             auto   单字/双字小块，自动判向（默认）
             tstrip TLP 竖排文字条（8bpp 24px 宽，整条重排）
      译文 = 改成什么
      备注 = 给人看的说明（含「跳过」则跳过该行）

用法：
    python tools/30_字块工作台.py --review     # 只出审阅图，绝不触碰镜像
    python tools/30_字块工作台.py --write      # 通过后写回试验版镜像 + 回读验证

产出：
    02_双界仪/07_试验版/审阅图.png           vbar/auto 逐块对照
    02_双界仪/07_试验版/审阅图_<容器>.png    tstrip 逐页对照（原版行 / 汉化行）
    02_双界仪/07_试验版/字块清单_结果.csv    每块状态

设计说明
--------
* 改字永远从「原盘」块出发（幂等）；写回落在试验版镜像并以试验版为基准，
  保留此前批次已写回的改动。
* tstrip 的背景处理：24px 宽条两侧 3px 为净石纹，中间 16px 全部按
  「左右边缘逐行插值 + 16 级量化 + 有序抖动」重建 —— 既抹掉旧字又让
  BPE 重编码缩小（实测每条 -1200B 左右），解决石纹噪声膨胀问题。
* tstrip 背景策略（第 6 版，本次修正）：**背景是画面信息的一部分，
  一个像素都不许动**。第 3 版整条重建、第 5 版借纹理重铺走廊，都是在
  改写背景云纹 —— 那会破坏原画表达，本版全部废弃。
  现在**默认 bg='inpaint'**（用户 2026-10-08 定案）：只把旧字笔画像素按四周
  背景插值填补，掩码之外的石纹一像素不动 —— 旧字笔画属于"字体"而非背景，
  抹掉它正是"只对字体做调整"。另留两个仅供对照的方案（见 --bg）：
    inpaint  仅旧字笔画像素按四周背景插值（背景其余像素不动）★默认
    none     背景绝对零改动，旧字笔画原样留在新字底下（实测不可行：旧字从
             新字空隙与未覆盖格子大量露出，见 审阅图_TLP0_none.png）
    corridor 走廊借同页石纹条重铺（旧方案，大面积改背景，已否决，仅存档）
"""
import os
import re
import sys
import glob
import csv
import struct
import shutil
import importlib.util
from collections import Counter, OrderedDict
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTDIR = os.path.join(ROOT, '02_双界仪/07_试验版')
FONT_PATH = r'C:\Windows\Fonts\simhei.ttf'
MANIFEST = os.path.join(OUTDIR, '字块清单.csv')
SRC_FILE = 'DTPAC.PAC'
MIRROR = 'Soukaigi (Japan) (Disc 1) [汉化试验].bin'

INK, EDGE = 9, 4                 # 石碑条笔画/边缘索引

# vbar 几何（STAT 石碑条实测值）
VBAR_GEOM = {
    'STAT': dict(x0=26, y0=32, x1=45, y1=126, band0=124, band1=150,
                 top=37.0, step=17.0, size=16, cx=36),
}
# auto 类型的净纹理供体块（同容器内）
DONOR_BLOCK = {'STAT': 25}
# tstrip 几何（TLP 竖排文字条，24px 宽 8bpp）
TSTRIP_GEOM = dict(y0=5, pitch=15, size=15, cx=12)
TSTRIP_XL, TSTRIP_XR = 4, 19    # 文字走廊（旧字所在，整条重铺）
OUTLINE = 1               # 文字描边宽度（像素，菱形膨胀）
DONOR_EID = {0: 1, 1: 3, 2: 5}  # 页组 -> 同容器纯石纹供体条（页号 = eid//30）


def load(rel, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def lum(c):
    r = (c & 31) << 3
    g = ((c >> 5) & 31) << 3
    b = ((c >> 10) & 31) << 3
    return (r * 299 + g * 587 + b * 114) // 1000


def chans(c):
    return ((c & 31) << 3, ((c >> 5) & 31) << 3, ((c >> 10) & 31) << 3)


def idx_to_img(idx, clut):
    h, w = len(idx), len(idx[0])
    im = Image.new('RGB', (w, h))
    im.putdata([chans(clut[v]) if v < len(clut) else (0, 0, 0)
                for row in idx for v in row])
    return im


def nearest_pal(clut, rgb):
    """在调色板里找与 rgb 最接近的索引。"""
    best, bk = None, 0
    for k, c in enumerate(clut):
        r, g, b = chans(c)
        d = (r - rgb[0]) ** 2 + (g - rgb[1]) ** 2 + (b - rgb[2]) ** 2
        if best is None or d < best:
            best, bk = d, k
    return bk


def glyph_solid(mask, thr=128):
    """字体遮罩 -> 裁到实际笔画的二值矩阵（True = 笔画）。"""
    bb = mask.getbbox()
    if bb is None:
        return None
    m = mask.crop(bb)
    mp = m.load()
    return [[mp[x, y] >= thr for x in range(m.width)] for y in range(m.height)]


def blit_glyph(idx, solid, px, py, ink, edge, dilate=1):
    """画字：先按菱形膨胀 dilate 画一圈描边（edge），再画笔画本体（ink）。

    这是"描边"的真正实现 —— 无论底下背景是深石纹还是泛白亮块，
    笔画外侧总有一圈对比色托底，字不会再消失。
    """
    h, w = len(idx), len(idx[0])
    mh, mw = len(solid), len(solid[0])

    if dilate > 0:                       # ---- 描边环带 ----
        for yy in range(-dilate, mh + dilate):
            for xx in range(-dilate, mw + dilate):
                if 0 <= yy < mh and 0 <= xx < mw and solid[yy][xx]:
                    continue             # 本体区域跳过（后面才画）
                near = False
                for dy in range(-dilate, dilate + 1):
                    for dx in range(-dilate, dilate + 1):
                        if abs(dy) + abs(dx) > dilate:
                            continue
                        y2, x2 = yy + dy, xx + dx
                        if 0 <= y2 < mh and 0 <= x2 < mw and solid[y2][x2]:
                            near = True
                            break
                    if near:
                        break
                if not near:
                    continue
                ty, tx = py + yy, px + xx
                if 0 <= ty < h and 0 <= tx < w:
                    idx[ty][tx] = edge

    for yy in range(mh):                 # ---- 笔画本体 ----
        row = solid[yy]
        for xx in range(mw):
            if not row[xx]:
                continue
            ty, tx = py + yy, px + xx
            if 0 <= ty < h and 0 <= tx < w:
                idx[ty][tx] = ink


# --------------------------------------------------------------- TIM 通用
def tim_decode(data):
    """TIM(4/8bpp+CLUT) -> (idx[行][列], clut, meta)。"""
    magic, flags = struct.unpack('<II', data[:8])
    if magic != 0x10:
        raise ValueError('非 TIM 魔数: %s' % data[:4].hex())
    bpp = flags & 7
    p = 8
    clut = []
    if flags & 8:
        csz, = struct.unpack('<I', data[p:p + 4])
        n = (csz - 12) // 2
        clut = list(struct.unpack('<%dH' % n, data[p + 12:p + 12 + n * 2]))
        p += csz
    isz, = struct.unpack('<I', data[p:p + 4])
    ix, iy, iw, ih = struct.unpack('<4H', data[p + 4:p + 12])
    px = data[p + 12:p + isz]
    head = data[:p + 12]
    if bpp == 0:                                   # 4bpp
        w = iw * 4
        rowb = iw * 2
        idx = []
        for row in range(ih):
            line = px[row * rowb:(row + 1) * rowb]
            idx.append([(line[c // 2] & 0xF) if c % 2 == 0 else (line[c // 2] >> 4)
                        for c in range(w)])
    elif bpp == 1:                                 # 8bpp
        w = iw * 2
        idx = [list(px[row * w:(row + 1) * w]) for row in range(ih)]
    else:
        raise ValueError('bpp=%d 未支持' % bpp)
    return idx, clut, dict(bpp=bpp, head=head, iw=iw, ih=ih, w=w, h=ih)


def tim_encode(idx, meta):
    """索引图 -> TIM 字节（头与 CLUT 原样保留）。"""
    bpp, head, iw, ih = meta['bpp'], meta['head'], meta['iw'], meta['ih']
    out = bytearray(head)
    if bpp == 0:
        for y in range(ih):
            row = idx[y]
            for bx in range(iw * 2):
                out.append(((row[bx * 2 + 1] & 0xF) << 4) | (row[bx * 2] & 0xF))
    else:
        out += bytes(v for row in idx for v in row)
    return bytes(out)


# --------------------------------------------------------------- 渲染器
def render_vbar(idx, text, geom):
    """竖排条（石碑类）：擦除中区 → 顶部对齐竖排居中重绘。"""
    h, w = len(idx), len(idx[0])
    x0, y0 = geom['x0'], geom['y0']
    x1, y1 = min(geom['x1'], w), min(geom['y1'], h)
    b0, b1 = geom['band0'], geom['band1']
    for y in range(y0, y1):
        sy = b0 + (y - y0) % (b1 - b0)
        for x in range(x0, x1):
            idx[y][x] = idx[sy][x]

    font = ImageFont.truetype(FONT_PATH, geom['size'])
    y = float(geom['top'])
    step, cx = geom['step'], geom['cx']
    placed = 0
    for ch in text:
        mask = Image.new('L', (64, 64), 0)
        ImageDraw.Draw(mask).text((16, 16), ch, font=font, fill=255)
        bb = mask.getbbox()
        if bb is None:
            y += step
            continue
        mask = mask.crop(bb)
        mp = mask.load()
        px = cx - mask.width // 2
        py = int(y + (step - mask.height) // 2)
        if py >= y1:
            break
        for yy in range(mask.height):
            for xx in range(mask.width):
                ty, tx = py + yy, px + xx
                if not (0 <= ty < h and 0 <= tx < w):
                    continue
                v = mp[xx, yy]
                if v >= 140:
                    idx[ty][tx] = INK
                elif v >= 60:
                    idx[ty][tx] = EDGE
        y += step
        placed += 1
    return dict(kind='vbar', ink=INK, edge=EDGE, placed=placed,
                slots=int((y1 - geom['top']) // step))


def edit_auto(idx, clut, text, eid, donor):
    """单字/双字小块：自动判向（黑底白字 / 石底黑字）→ 擦除 → 居中重绘。"""
    h, w = len(idx), len(idx[0])
    cnt = Counter(v for row in idx for v in row)
    used = [i for i in cnt if cnt[i] > 0]
    lums = {i: (lum(clut[i]) if i < len(clut) else 0) for i in used}

    light_glyph = max(lums[i] for i in used) >= 180
    if light_glyph:
        dom = max(used, key=lambda i: cnt[i])
        glyph = [(y, x) for y in range(h) for x in range(w)
                 if idx[y][x] != 0 and lums[idx[y][x]] >= 30]
        order = sorted((i for i in used if i != 0 and cnt[i] >= 20),
                       key=lambda i: lums[i], reverse=True)
        ink = order[0]
        edge = next((i for i in order[1:] if lums[i] <= lums[ink] - 24), order[1])
    else:
        glyph = [(y, x) for y in range(h) for x in range(w)
                 if idx[y][x] != 0 and lums[idx[y][x]] <= 30]
        order = sorted((i for i in used if i != 0 and cnt[i] >= 10),
                       key=lambda i: lums[i])
        ink = order[0]
        edge = next((i for i in order[1:] if lums[i] >= lums[ink] + 8), order[1])

    if light_glyph:
        for y, x in glyph:
            idx[y][x] = dom
    elif donor:
        drows, dw, dh = donor
        off = (eid * 5) % max(1, dh - h)
        for y, x in glyph:
            idx[y][x] = drows[(y + off) % dh][x % dw]
    else:
        fill = max((i for i in used if i != 0), key=lambda i: cnt[i])
        for y, x in glyph:
            idx[y][x] = fill

    if (w, h) == (32, 40) and len(text) == 2:
        jobs = [(text[0], w // 2, 11), (text[1], w // 2, 29)]
        fpx = 15
    elif w <= 16 and len(text) >= 1:
        jobs = [(text[0], w // 2, h // 2)]
        fpx = 15
    else:
        jobs = [(text, w // 2, h // 2)]
        fpx = 28
    for ch, cx, cy in jobs:
        font = ImageFont.truetype(FONT_PATH, fpx)
        mask = Image.new('L', (fpx * 2, fpx * 2), 0)
        ImageDraw.Draw(mask).text((fpx // 2, fpx // 2), ch, font=font, fill=255)
        bb = mask.getbbox()
        if bb is None:
            continue
        mask = mask.crop(bb)
        mp = mask.load()
        ox, oy = cx - mask.width // 2, cy - mask.height // 2
        for yy in range(mask.height):
            for xx in range(mask.width):
                ty, tx = oy + yy, ox + xx
                if not (0 <= ty < h and 0 <= tx < w) or idx[ty][tx] == 0:
                    continue
                v = mp[xx, yy]
                if v >= 140:
                    idx[ty][tx] = ink
                elif v >= 60:
                    idx[ty][tx] = edge
    return dict(kind='auto', ink=ink, edge=edge, nglyph=len(glyph), light=light_glyph)


def dilate_mask(mask, r):
    """布尔掩码按 r 像素方形膨胀。"""
    h, w = len(mask), len(mask[0])
    out = [row[:] for row in mask]
    for y in range(h):
        for x in range(w):
            if mask[y][x]:
                continue
            hit = False
            for dy in range(-r, r + 1):
                if hit:
                    break
                for dx in range(-r, r + 1):
                    yy, xx = y + dy, x + dx
                    if 0 <= yy < h and 0 <= xx < w and mask[yy][xx]:
                        hit = True
                        break
            out[y][x] = hit
    return out


def _sat(clut, v):
    c = chans(clut[v]) if v < len(clut) else (0, 0, 0)
    return max(c) - min(c)


def glyph_style(idx, clut):
    """判字色风格：整条近白（白核占比 >40%）且确有黑字 → 浅底黑字条。"""
    h, w = len(idx), len(idx[0])
    nw = nb = 0
    for row in idx:
        for v in row:
            if v >= len(clut):
                continue
            L = lum(clut[v])
            if L >= 180 and _sat(clut, v) <= 48:
                nw += 1
            elif L <= 70 and _sat(clut, v) <= 40:
                nb += 1
    return not (nw > h * w * 0.4 and nb >= 30)


def detect_glyph_mask(idx, clut, white_style):
    """（供体缺失时的回退路径）检测旧字像素掩码。

    字核（白字条=亮低饱和 / 黑字条=暗低饱和）+ 限深扩张吞描边过渡带。
    """
    h, w = len(idx), len(idx[0])
    lp = [[lum(clut[v]) if v < len(clut) else 0 for v in row] for row in idx]
    sp = [[_sat(clut, v) for v in row] for row in idx]
    if white_style:
        core = [[lp[y][x] >= 180 and sp[y][x] <= 48 for x in range(w)]
                for y in range(h)]
    else:
        core = [[lp[y][x] <= 70 and sp[y][x] <= 40 for x in range(w)]
                for y in range(h)]
    if sum(map(sum, core)) < 30:
        return [[False] * w for _ in range(h)]
    mask = dilate_mask(core, 1)
    for _ in range(2):                    # 限深吞并描边/过渡像素
        ring = dilate_mask(mask, 1)
        for y in range(h):
            for x in range(w):
                if ring[y][x] and not mask[y][x]:
                    if white_style and lp[y][x] <= 110:
                        mask[y][x] = True
                    elif not white_style and lp[y][x] >= 170:
                        mask[y][x] = True
    return dilate_mask(mask, 1)


def inpaint(idx, clut, mask):
    """对掩码像素做四方向（上下左右最近的真实像素）距离加权插值修补。

    掩码外一像素不动，云雾石纹完整保留；确定性抖动防止色带。
    """
    h, w = len(idx), len(idx[0])
    pal = [chans(c) for c in clut]
    for y in range(h):
        for x in range(w):
            if not mask[y][x]:
                continue
            refs = []
            for dy, dx in ((0, -1), (0, 1), (-1, 0), (1, 0)):
                d = 1
                while True:
                    yy, xx = y + dy * d, x + dx * d
                    if not (0 <= yy < h and 0 <= xx < w):
                        break
                    if not mask[yy][xx]:
                        refs.append(pal[idx[yy][xx]])
                        break
                    d += 1
            if not refs:
                continue
            num = [0.0, 0.0, 0.0]
            for c in refs:                # 近处权重高（反向距离平方）
                wgt = 1.0 / len(refs)
                for k in range(3):
                    num[k] += wgt * c[k]
            d_jit = (((x * 7 + y * 13) % 5) - 2) * 5
            rgb = [max(0, min(255, int(round(num[k] + d_jit))))
                   for k in range(3)]
            idx[y][x] = nearest_pal(clut, rgb)


def _rebuild_corridor(idx, clut, donor, eid):
    """文字走廊(TSTRIP_XL..XR)整条从同页供体条借真实云纹重铺。

    做法：从供体条抠一条与走廊同宽的竖带整块贴入（纹理完全真实连贯），
    竖带位置 = 行亮度轮廓与条自身边缘最接近的切片；逐行只做 ±12% 的
    亮度校正衔接明暗；走廊左右 2px 与条自身净石纹交叉渐融消竖向接缝。
    颜色经"本条已用色"最近换算（防调色板陷阱色，见下）。
    """
    didx, dclut, dw, dh = donor
    h, w = len(idx), len(idx[0])
    XL, XR = TSTRIP_XL, TSTRIP_XR
    bw = XR - XL + 1

    dl = [[lum(dclut[v]) if v < len(dclut) else 0 for v in row] for row in didx]
    bases = list(range(0, max(1, dw - bw + 1), 2))
    dmean = [[sum(dl[y][b:b + bw]) / float(bw) for b in bases]
             for y in range(dh)]
    edge_xs = list(range(0, XL)) + list(range(XR + 1, w))
    tgt = [sum(lum(clut[idx[y][x]]) for x in edge_xs) / float(len(edge_xs))
           for y in range(h)]

    # 选竖带：行亮度"轮廓形状"最接近（双方各自去均值后比差值）
    def prof(a):
        m = sum(a) / float(len(a))
        return [v - m for v in a]
    pt = prof(tgt[:dh])
    best_bi, best_c = 0, None
    for bi, b0 in enumerate(bases):
        pd = prof([dmean[y][bi] for y in range(dh)])
        c = sum(abs(a - b2) for a, b2 in zip(pt, pd))
        if best_c is None or c < best_c:
            best_bi, best_c = bi, c
    best_b = bases[best_bi]

    # 换算目标只限"本条实际用到的颜色"：clut 里有少量本图未使用的
    # 高饱和红条目（陷阱色），全调色板就近会掉进去变红斑
    uidx = sorted({i for row in idx for i in row if i < len(clut)})
    upal = [chans(clut[i]) for i in uidx]
    cache = {}

    def conv(rgb8):
        if rgb8 not in cache:
            r, g, b = rgb8
            best, bk = None, uidx[0]
            for kk, (rr, gg, bb) in zip(uidx, upal):
                d = (rr - r) ** 2 + (gg - g) ** 2 + (bb - b) ** 2
                if best is None or d < best:
                    best, bk = d, kk
            cache[rgb8] = bk
        return cache[rgb8]

    for y in range(h):
        k = max(0.88, min(1.12, tgt[y] / max(8.0, dmean[y % dh][best_bi])))
        row = didx[y % dh]
        for x in range(XL, XR + 1):
            r, g, b = chans(dclut[row[best_b + x - XL]])
            idx[y][x] = conv((min(255, int(r * k)), min(255, int(g * k)),
                              min(255, int(b * k))))

    # 走廊两侧 2px 与条自身净石纹交叉渐融，消竖向接缝
    for y in range(h):
        for x, ref, wl in ((XL, XL - 1, 0.45), (XL + 1, XL - 1, 0.2),
                           (XR - 1, XR + 1, 0.2), (XR, XR + 1, 0.45)):
            c1 = chans(clut[idx[y][x]])
            c2 = chans(clut[idx[y][ref]])
            mix = tuple(int(round(c1[k2] * (1 - wl) + c2[k2] * wl))
                        for k2 in range(3))
            idx[y][x] = conv(mix)


def render_tstrip(idx, clut, text, donor=None, eid=0, bg='none'):
    """TLP 竖排文字条（24px 宽 8bpp）：背景按 bg 策略 → 描边重绘中文。

    第 6 版默认 bg='none'（背景零改动）：不改动任何背景像素，只把带
    1px 描边的中文覆盖画在旧字位置上。字体参数（15px / 1px 描边 /
    白字黑边·黑字白边）已实机验收，保持不变。
    """
    h, w = len(idx), len(idx[0])
    g = TSTRIP_GEOM
    used = [i for i in Counter(v for row in idx for v in row) if i < len(clut)]
    lums = {i: lum(clut[i]) for i in used}

    white_style = glyph_style(idx, clut)
    nfill = 0
    if bg == 'corridor' and donor:        # 旧方案（仅对照，会改背景）
        _rebuild_corridor(idx, clut, donor, eid)
        nfill = (TSTRIP_XR - TSTRIP_XL + 1) * h
    elif bg == 'inpaint':                 # 仅抹旧字笔画（背景其余不动）
        mask = detect_glyph_mask(idx, clut, white_style)
        nfill = sum(map(sum, mask))
        inpaint(idx, clut, mask)
    # bg == 'none'：背景零改动（默认）

    if white_style:                       # 深底白字黑边（同原版）
        ink = max(used, key=lambda i: lums[i])
        edge = min(used, key=lambda i: lums[i])
    else:                                 # 浅底黑字白边（同原版）
        ink = min(used, key=lambda i: lums[i])
        edge = max(used, key=lambda i: lums[i])

    font = ImageFont.truetype(FONT_PATH, g['size'])
    y = float(g['y0'])
    placed = 0
    for ch in text:
        mask_g = Image.new('L', (g['size'] * 3, g['size'] * 3), 0)
        ImageDraw.Draw(mask_g).text((g['size'], g['size']), ch, font=font, fill=255)
        solid = glyph_solid(mask_g)
        if solid is None:
            y += g['pitch']
            continue
        mh, mw = len(solid), len(solid[0])
        if int(y) + mh > h:
            sys.stderr.write('警告: 条高 %d 放不下更多字（已放 %d）\n' % (h, placed))
            break
        blit_glyph(idx, solid, g['cx'] - mw // 2, int(y), ink, edge, OUTLINE)
        y += g['pitch']
        placed += 1

    return dict(kind='tstrip', ink=ink, edge=edge, placed=placed,
                style='白字' if white_style else '黑字', nmask=nfill,
                outline=OUTLINE, bg=bg,
                cap=(h - g['y0'] - g['size']) // g['pitch'] + 1)




# --------------------------------------------------------------- 数据装载
_open_cache = {}


def open_source(binp):
    key = os.path.abspath(binp)
    if key in _open_cache:
        return _open_cache[key]
    m = load('tools/21_PS1解包.py', 'unpack21')
    img = m.DiscImage(binp)
    files = m.iso_walk(img, struct.unpack('<I', img.iso_block(16)[158:162])[0],
                       struct.unpack('<I', img.iso_block(16)[166:170])[0], '', [])
    lba0 = fsize = None
    for fpath, lba, fs in files:
        if os.path.basename(fpath).upper() == SRC_FILE:
            lba0, fsize = lba, fs
            break
    pac = img.read_extent(lba0, fsize)
    img.close()
    _open_cache[key] = (m, lba0, fsize, pac)
    return _open_cache[key]


def read_manifest():
    if not os.path.exists(MANIFEST):
        sys.exit('找不到清单：%s' % MANIFEST)
    rows = []
    with open(MANIFEST, encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f):
            r = {(k or '').strip(): (v or '').strip() for k, v in r.items()}
            if not r.get('容器') or not str(r.get('块号', '')).strip():
                continue
            if '跳过' in r.get('备注', ''):
                continue
            r['块号'] = int(r['块号'])
            r['类型'] = (r.get('类型') or 'auto').lower()
            rows.append(r)
    return rows


def make_bpe(b26, new_tim, ncolors=256):
    return b26.make_bpe_block(new_tim, ncolors)[0]


def rebuild_entry(blk_base, hdr, ients, reps, esz):
    out = bytearray(b'PAC ' + struct.pack('<I', len(ients)))
    dbuf = bytearray()
    for eid, off, size in ients:
        body = reps[eid] if eid in reps else blk_base[hdr + off:hdr + off + size]
        while len(dbuf) % 4:
            dbuf.append(0)
        out += struct.pack('<H', eid)
        out += struct.pack('<I', len(dbuf))[:3]
        out += struct.pack('<I', len(body))[:3]
        dbuf += body
    out += dbuf
    if len(out) < esz:
        out += b'\x00' * (esz - len(out))
    assert len(out) == esz, '条目大小必须不变 %d != %d' % (len(out), esz)
    return bytes(out)


# --------------------------------------------------------------- 审阅图
def make_sheet(panels, path, title):
    if not panels:
        return
    MAXW, MAXH = 120, 170
    cellw = 2 * (MAXW + 16) + 130
    cellh = MAXH + 46
    cols = max(1, min(5, len(panels)))
    rows = (len(panels) + cols - 1) // cols
    sheet = Image.new('RGB', (30 + cols * cellw, 64 + rows * cellh), (18, 18, 22))
    ds = ImageDraw.Draw(sheet)
    ft = ImageFont.truetype(FONT_PATH, 18)
    fl = ImageFont.truetype(FONT_PATH, 12)
    ds.text((24, 14), title, font=ft, fill=(255, 230, 120))
    for k, p in enumerate(panels):
        gx, gy = k % cols, k // cols
        x0, y0 = 30 + gx * cellw, 60 + gy * cellh
        sc = max(1, min(MAXW // max(p['w'], 1), MAXH // max(p['h'], 1)))
        for j, key in enumerate(('oim', 'nim')):
            im = p[key]
            im = im.resize((p['w'] * sc, p['h'] * sc), Image.NEAREST)
            px = x0 + j * (MAXW + 16)
            sheet.paste(im, (px, y0))
            ds.text((px, y0 + im.height + 2), '原版' if j == 0 else '汉化',
                    font=fl, fill=(150, 210, 255) if j == 0 else (150, 255, 170))
        dx = x0 + 2 * (MAXW + 16) + 4
        ds.text((dx, y0 + 4), '%s_%d' % (p['cont'], p['eid']), font=fl, fill=(200, 200, 200))
        ds.text((dx, y0 + 22), p['typ'], font=fl, fill=(160, 160, 160))
        ds.text((dx, y0 + 40), '-> %s' % p['text'], font=fl, fill=(160, 255, 170))
    sheet.save(path)


def make_tstrip_sheet(panels, path, title):
    """tstrip 审阅：按页分组，每组上排原版 / 下排汉化，页与页横向并排。"""
    if not panels:
        return
    S = 3
    pages = OrderedDict()
    for p in panels:
        pages.setdefault(p.get('page') or '页?', []).append(p)
    for pl in pages.values():
        pl.sort(key=lambda p: -p['eid'])
    blocks = []
    for page, pl in pages.items():
        maxh = max(p['h'] for p in pl)
        wsum = sum(p['w'] * S + 8 for p in pl)
        blocks.append((page, pl, maxh, wsum))
    W = max(b[3] for b in blocks) + 40
    H = sum(b[2] * S * 2 + 110 for b in blocks) + 60
    sheet = Image.new('RGB', (W, H), (18, 18, 22))
    ds = ImageDraw.Draw(sheet)
    ft = ImageFont.truetype(FONT_PATH, 18)
    fl = ImageFont.truetype(FONT_PATH, 13)
    ds.text((20, 16), title, font=ft, fill=(255, 230, 120))
    y = 54
    for page, pl, maxh, wsum in blocks:
        ds.text((24, y), '页 %s（左→右 = 阅读顺序）' % page, font=fl, fill=(200, 200, 200))
        y += 26
        for rowi, key, label, color in ((0, 'oim', '原版', (150, 210, 255)),
                                        (1, 'nim', '汉化', (150, 255, 170))):
            x = 24
            for p in pl:
                im = p[key].resize((p['w'] * S, p['h'] * S), Image.NEAREST)
                sheet.paste(im, (x, y))
                ds.text((x, y - 16) if rowi == 0 else (x, y + im.height + 2),
                        '%d' % p['eid'], font=fl, fill=color)
                x += p['w'] * S + 8
            y += maxh * S + 26
        ds.text((24, y - 8), '—', font=fl, fill=(90, 90, 90))
        y += 30
    sheet.save(path)


# --------------------------------------------------------------- 主流程
def main():
    mode = 'write' if '--write' in sys.argv else 'review'
    bg = 'inpaint'        # 项目标准（用户 2026-10-08 定）：只抹旧字笔画，背景其余零改动
    if '--bg' in sys.argv:
        bg = sys.argv[sys.argv.index('--bg') + 1].lower()
    if bg not in ('none', 'inpaint', 'corridor'):
        sys.exit('--bg 只支持 none / inpaint / corridor')
    rows = read_manifest()
    print('清单 %d 行（模式：%s，背景策略：%s）' % (len(rows), mode, bg))

    m = load('tools/21_PS1解包.py', 'unpack21')
    b = load('tools/22_BPE解压.py', 'bpe22')
    b26 = load('tools/26_BPE打包.py', 'bpe26')

    binp = None
    for name in sorted(os.listdir(m.ROMDIR)):
        d = os.path.join(m.ROMDIR, name)
        if os.path.isdir(d) and re.search(r'Disc\s*1', name, re.I):
            binp = glob.glob(os.path.join(d, '*.bin'))[0]
            break
    _, lba0, fsize, pac_orig = open_source(binp)
    dpac = {n.rstrip('\x00 '): (o, s) for n, o, s in m.dpac_parse(pac_orig)}

    newbin = os.path.join(OUTDIR, MIRROR)
    if os.path.exists(newbin):
        _, _, _, pac_base = open_source(newbin)
        print('基准: 试验版镜像（保留已写回改动）')
    else:
        pac_base = pac_orig
        print('基准: 原盘镜像')

    groups = OrderedDict()
    for r in rows:
        groups.setdefault(r['容器'], []).append(r)

    all_reps = {}       # 容器 -> {块号: 新BPE字节}
    panels_gen, panels_strip = [], []
    results = []
    budgets = {}

    for cont, grows in groups.items():
        if cont not in dpac:
            for r in grows:
                results.append(dict(r, 状态='失败', 原因='DTPAC 无此容器'))
            continue
        eoff, esz = dpac[cont]
        o_blk = pac_orig[eoff:eoff + esz]
        o_hdr, o_ients = m.pac_parse(o_blk)
        omap = {e: (o, s) for e, o, s in o_ients}

        base_blk = pac_base[eoff:eoff + esz]
        b_hdr, b_ients = m.pac_parse(base_blk)
        last_end = max(o + s for _, o, s in b_ients)
        tail_free = esz - last_end
        budgets[cont] = tail_free

        donors = {}
        tdonors = {}                      # (容器, 页组) -> 供体石纹条
        reps = {}
        total_grow = 0
        for r in grows:
            eid, typ, text = r['块号'], r['类型'], r['译文']
            if not text:
                results.append(dict(r, 状态='跳过', 原因='译文为空'))
                continue
            if eid not in omap:
                results.append(dict(r, 状态='失败', 原因='原盘无此块'))
                continue
            try:
                oo, ss = omap[eid]
                body = o_blk[o_hdr + oo:o_hdr + oo + ss]
                data, _ = b.decompress_bpe_block(body)
                idx, clut, meta = tim_decode(data)
                oidx = [row[:] for row in idx]

                if typ == 'vbar':
                    geom = VBAR_GEOM.get(cont)
                    if not geom:
                        results.append(dict(r, 状态='失败', 原因='未配置 %s vbar 几何' % cont))
                        continue
                    info = render_vbar(idx, text, geom)
                elif typ == 'tstrip':
                    pg = (eid // 30) if cont.startswith('TLP') else 0
                    dk = (cont, pg)
                    if bg == 'corridor' and dk not in tdonors:
                        tdonors[dk] = None
                        deid = DONOR_EID.get(pg)
                        if deid is not None and deid in omap:
                            do_, ds_ = omap[deid]
                            ddata, _ = b.decompress_bpe_block(
                                o_blk[o_hdr + do_:o_hdr + do_ + ds_])
                            didx, dclut, dmeta = tim_decode(ddata)
                            tdonors[dk] = (didx, dclut, dmeta['w'], dmeta['h'])
                    info = render_tstrip(idx, clut, text, tdonors.get(dk), eid, bg)
                else:
                    if cont not in donors and cont in DONOR_BLOCK:
                        de = DONOR_BLOCK[cont]
                        do, ds_ = omap[de]
                        ddata, _ = b.decompress_bpe_block(o_blk[o_hdr + do:o_hdr + do + ds_])
                        didx, _, dmeta = tim_decode(ddata)
                        donors[cont] = (didx, dmeta['w'], dmeta['h'])
                    info = edit_auto(idx, clut, text, eid, donors.get(cont))

                new_tim = tim_encode(idx, meta)
                assert len(new_tim) == len(data), '块 %d 重建大小不符' % eid
                nb = make_bpe(b26, new_tim)
                reps[eid] = nb
                total_grow += len(nb) - len(body)
                page = re.search(r'页(\d+)', r.get('备注', ''))
                panel = dict(cont=cont, eid=eid, typ=typ, text=text,
                             oim=idx_to_img(oidx, clut), nim=idx_to_img(idx, clut),
                             w=meta['w'], h=meta['h'])
                if typ == 'tstrip':
                    panel['page'] = page.group(1) if page else '?'
                    panels_strip.append(panel)
                else:
                    panels_gen.append(panel)
                results.append(dict(r, 状态='已改', 原块字节=len(body), 新块字节=len(nb),
                                    变化=len(nb) - len(body)))
                extra = ''
                if typ == 'tstrip' and 'bg' in info:
                    bgtxt = {'none': '背景零改动', 'inpaint': '仅抹旧字%dpx',
                             'corridor': '走廊重铺(改背景)'}.get(
                                 info['bg'], info['bg'])
                    if info['bg'] == 'inpaint':
                        bgtxt = bgtxt % info['nmask']
                    extra = '  %s %s 描边%dpx' % (bgtxt, info['style'], info['outline'])
                print('%-5s %-4d %-6s %-14s %dx%-4d 块 %d → %d (%+d) [尾部余 %d]%s'
                      % (cont, eid, typ, text[:7], meta['w'], meta['h'],
                         len(body), len(nb), len(nb) - len(body), tail_free, extra))
            except Exception as ex:
                results.append(dict(r, 状态='失败', 原因=str(ex)))
                print('%-5s %-4d 失败: %s' % (cont, eid, ex))
        if reps:
            all_reps[cont] = dict(reps=reps, eoff=eoff, esz=esz,
                                  base_blk=base_blk, b_hdr=b_hdr, b_ients=b_ients,
                                  grow=total_grow, tail=tail_free)

    # 审阅图 + 结果表
    os.makedirs(OUTDIR, exist_ok=True)
    make_sheet(panels_gen, os.path.join(OUTDIR, '审阅图.png'),
               '字块工作台 · 审阅（左原版 / 右汉化）%s' % ('· 仅预览' if mode == 'review' else ''))
    for cont in {p['cont'] for p in panels_strip}:
        make_tstrip_sheet([p for p in panels_strip if p['cont'] == cont],
                          os.path.join(OUTDIR, '审阅图_%s_%s.png' % (cont, bg)),
                          '%s 竖排文字条审阅 · 背景策略=%s（上原版 / 下汉化）%s'
                          % (cont, bg, '· 仅预览' if mode == 'review' else ''))
    res_path = os.path.join(OUTDIR, '字块清单_结果.csv')
    with open(res_path, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=['容器', '块号', '类型', '译文', '状态', '原因',
                                          '原块字节', '新块字节', '变化', '备注'],
                           extrasaction='ignore')
        w.writeheader()
        for r in results:
            w.writerow(r)
    print('\n审阅图 -> 02_双界仪/07_试验版/审阅图*.png')
    print('结果表 -> 02_双界仪/07_试验版/字块清单_结果.csv')

    if mode == 'review':
        print('\n（--review：未写任何镜像。核对审阅图后再跑 --write）')
        return 0

    # ---- 写回（逐容器）----
    if not all_reps:
        sys.exit('无有效改动，中止写回')
    if not os.path.exists(newbin):
        shutil.copyfile(binp, newbin)
    try:
        for cont, job in sorted(all_reps.items()):
            if job['grow'] > job['tail'] - 4:
                sys.exit('%s 空间不足: 膨胀 %+d > 尾部 %d' % (cont, job['grow'], job['tail']))
            entry = rebuild_entry(job['base_blk'], job['b_hdr'], job['b_ients'],
                                  job['reps'], job['esz'])
            t27 = load('tools/27_写回试验.py', 'w27')
            t27.write_pac_region(newbin, lba0, job['eoff'], entry)
            print('%s: 已写回 %d 块 (膨胀 %+d / 尾部 %d)'
                  % (cont, len(job['reps']), job['grow'], job['tail']))
    except PermissionError:
        sys.exit('写入失败：试验版镜像被占用（模拟器可能开着）。请退出后重跑。')
    _open_cache.clear()          # 写回后必须失效缓存，否则回读拿到旧数据

    # 回读验证
    print()
    okall = True
    for cont, job in sorted(all_reps.items()):
        eoff, esz = job['eoff'], job['esz']
        _, _, _, pac2 = open_source(newbin)
        blk2 = pac2[eoff:eoff + esz]
        h2, i2 = m.pac_parse(blk2)
        ok = 0
        for eid, off, size in i2:
            body2 = blk2[h2 + off:h2 + off + size]
            if eid in job['reps']:
                ok += body2 == job['reps'][eid]
            else:
                o0, s0 = next((o, s) for e, o, s in job['b_ients'] if e == eid)
                ok += body2 == job['base_blk'][job['b_hdr'] + o0:job['b_hdr'] + o0 + s0]
        okall &= (ok == len(i2))
        print('回读 %s: %d/%d 子块一致 %s' % (cont, ok, len(i2),
                                             '✓' if ok == len(i2) else '★有出入'))
    return 0 if okall else 1


if __name__ == '__main__':
    sys.exit(main())
