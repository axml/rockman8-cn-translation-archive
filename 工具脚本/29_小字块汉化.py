# -*- coding: utf-8 -*-
"""
29_小字块汉化.py —— 状态屏剩余文字批量汉化（宗派标签 + 属性小字池 + 名字池）

第二轮目标块（STAT 家族内，纯字形转换，语义不变）：
  STAT_22  宗派「陰陽」      -> 阴阳   (32x40 石牌, 2 字竖排)
  STAT_48  名字池「騎」      -> 骑     (32x32 白字黑底)
  STAT_111~158 属性小字池    -> 简体   (16x16 石纹底)

算法要点：
  * 判向：用色数最多的索引（背景主色）亮度 <45 => 黑底白字；否则 => 石底黑字
  * 字迹：黑底白字取亮度 >= 纹理中位数+55；石底黑字取亮度 <= 30（石纹噪点更亮的都算纹理）
  * 擦除：白字块填背景主色；石纹块从 STAT_25（32x104 净石牌）按块偏移连贯取纹理
    —— 不用随机混洗，保持字节对统计，BPE 重编码才不会膨胀
  * 索引 0 的像素一律不碰（透明/造型黑边）
  * 墨色/边缘从原字迹用色中选（按出现次数过滤罕见噪点色）

用法：python tools/29_小字块汉化.py
产出：02_双界仪/07_试验版/（镜像更新）、02_双界仪/07_试验版/小字块对比.png
"""
import os
import re
import sys
import glob
import struct
import importlib.util
from collections import Counter
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTDIR = os.path.join(ROOT, '02_双界仪/07_试验版')
FONT_PATH = r'C:\Windows\Fonts\simhei.ttf'

CONVERT = {}          # ← 已清空：用户策略「先不动日文汉字部分」，本批已回退
# 原第二批清单（如需恢复，把需要的条目搬回上面的 dict；已回退的镜像备份见
# 02_双界仪/07_试验版/_已回退_第二批小字块/）：
#   22: '阴阳', 48: '骑',
#   114: '气', 115: '黄', 116: '苍', 117: '龙', 124: '阳', 125: '阴',
#   127: '亚', 128: '无', 134: '练', 143: '钢', 147: '阎',
#   154: '银', 155: '镜', 158: '风',
#   （144 拿 / 152 霸 原字即简体同形，本就不需改）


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


def edit_block(idx, clut, text, eid, donor):
    """通用小字块改字。donor = (行列表, 宽, 高) 净石纹供体。返回打印信息。"""
    h = len(idx)
    w = len(idx[0])
    cnt = Counter(v for row in idx for v in row)
    used = [i for i in cnt if cnt[i] > 0]
    lums = {i: lum(clut[i]) if i < len(clut) else 0 for i in used}

    # 判向：调色板里"用到的"最大亮度 >= 180 => 白字渐变盘（黑底白字）；
    # 石纹盘最大亮度只有 ~161。不能用主色判（石块的墨色常是单项最多者）。
    light_glyph = max(lums[i] for i in used) >= 180

    if light_glyph:
        # 黑底白字（名字池）：除背景主色与索引 0 外全部算字迹，整擦
        dom = max(used, key=lambda i: cnt[i])
        glyph = [(y, x) for y in range(h) for x in range(w)
                 if idx[y][x] != 0 and lums[idx[y][x]] >= 30]
        order = sorted((i for i in used if i != 0 and cnt[i] >= 20),
                       key=lambda i: lums[i], reverse=True)
        ink = order[0]
        edge = next((i for i in order[1:] if lums[i] <= lums[ink] - 24), order[1])
    else:
        # 石底黑字：亮度 <= 30 的都是墨（含少量深色噪点，擦了由供体回填）
        glyph = [(y, x) for y in range(h) for x in range(w)
                 if idx[y][x] != 0 and lums[idx[y][x]] <= 30]
        order = sorted((i for i in used if i != 0 and cnt[i] >= 10),
                       key=lambda i: lums[i])
        ink = order[0]
        edge = next((i for i in order[1:] if lums[i] >= lums[ink] + 8), order[1])

    # 擦除
    if light_glyph:
        for y, x in glyph:
            idx[y][x] = dom
    else:
        drows, dw, dh = donor
        off = (eid * 5) % max(1, dh - h)
        for y, x in glyph:
            idx[y][x] = drows[(y + off) % dh][x % dw]

    # 重绘
    if (w, h) == (32, 40) and len(text) == 2:
        jobs = [(text[0], w // 2, 11), (text[1], w // 2, 29)]
        fpx = 15
    elif w <= 16:
        jobs = [(text, w // 2, h // 2)]
        fpx = 15
    else:
        jobs = [(text, w // 2, h // 2)]
        fpx = 28
    for ch, cx, cy in jobs:
        font = ImageFont.truetype(FONT_PATH, fpx)
        mask = Image.new('L', (fpx * 2, fpx * 2), 0)
        ImageDraw.Draw(mask).text((fpx // 2, fpx // 2), ch, font=font, fill=255)
        bb = mask.getbbox()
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
    return ink, edge, len(glyph), light_glyph


def main():
    if not CONVERT:
        print('CONVERT 为空（当前策略：日文汉字不转简体，本批已回退），无操作。')
        return 0
    m = load('tools/21_PS1解包.py', 'unpack21')
    b = load('tools/22_BPE解压.py', 'bpe22')
    b26 = load('tools/26_BPE打包.py', 'bpe26')
    t27 = load('tools/27_写回试验.py', 'w27')

    binp = None
    for name in sorted(os.listdir(m.ROMDIR)):
        d = os.path.join(m.ROMDIR, name)
        if os.path.isdir(d) and re.search(r'Disc\s*1', name, re.I):
            binp = glob.glob(os.path.join(d, '*.bin'))[0]
            break
    img = m.DiscImage(binp)
    files = m.iso_walk(img, struct.unpack('<I', img.iso_block(16)[158:162])[0],
                       struct.unpack('<I', img.iso_block(16)[166:170])[0], '', [])
    lba0 = fsize = None
    for fpath, lba, fs in files:
        if os.path.basename(fpath).upper() == 'DTPAC.PAC':
            lba0, fsize = lba, fs
            break
    pac_all = img.read_extent(lba0, fsize)
    img.close()

    dpac = {n.rstrip('\x00 '): (o, s) for n, o, s in m.dpac_parse(pac_all)}
    eoff, esz = dpac['STAT']

    # 基准：试验版镜像若已存在，其 STAT 含此前写回的改动（如石碑汉化），必须保留
    newbin = os.path.join(OUTDIR, 'Soukaigi (Japan) (Disc 1) [汉化试验].bin')
    if os.path.exists(newbin):
        img_b = m.DiscImage(newbin)
        pac_b = img_b.read_extent(lba0, fsize)
        img_b.close()
        blk = pac_b[eoff:eoff + esz]
        print('基准: 试验版镜像（保留已写回的改动）')
    else:
        blk = pac_all[eoff:eoff + esz]
        print('基准: 原盘镜像')
    hdr, ients = m.pac_parse(blk)

    # 改字永远从原盘块出发（保证幂等：重跑结果一致）
    blk_o = pac_all[eoff:eoff + esz]
    hdr_o, ients_o = m.pac_parse(blk_o)
    omap = {e: (o, s) for e, o, s in ients_o}

    # 供体：STAT_25 净石牌（32x104，与目标块同调色板族）
    body25 = next(blk[hdr + o:hdr + o + s] for e, o, s in ients if e == 25)
    data25, _ = b.decompress_bpe_block(body25)
    didx, dclut, _ = t27.tim_to_indices(data25)
    donor = (didx, len(didx[0]), len(didx))

    replace = {}
    panels = []
    total_grow = 0
    for eid, o, s in ients:
        if eid not in CONVERT:
            continue
        oo, ss = omap[eid]
        body = blk_o[hdr_o + oo:hdr_o + oo + ss]
        data, _ = b.decompress_bpe_block(body)
        idx, clut, meta = t27.tim_to_indices(data)
        w, h = meta['iw'] * 4, meta['ih']
        oidx = [r[:] for r in idx]
        ink, edge, nglyph, light_glyph = edit_block(idx, clut, CONVERT[eid], eid, donor)
        new_tim = t27.indices_to_tim(idx, meta)
        assert len(new_tim) == len(data), 'STAT_%d 重建大小不符' % eid
        nb, _st = b26.make_bpe_block(new_tim, 256)
        replace[eid] = nb
        total_grow += len(nb) - len(body)
        panels.append((eid, CONVERT[eid], oidx, [r[:] for r in idx], clut, w, h))
        print('STAT_%-4d %-2s %2dx%-3d %s 墨%d 边%d 字迹%-4dpx 块 %d -> %d (%+d)' %
              (eid, CONVERT[eid], w, h, '黑底白' if light_glyph else '石底黑',
               ink, edge, nglyph, len(body), len(nb), len(nb) - len(body)))

    last_end = max(o + s for _, o, s in ients)
    tail_free = esz - last_end
    print('\n合计膨胀 %+d 字节, 尾部空闲 %d -> %s' %
          (total_grow, tail_free, '放得下' if total_grow <= tail_free - 4 else '★超出!'))
    if total_grow > tail_free - 4:
        sys.exit('尾部空间不足，中止（未写回任何数据）')

    # ---- 重组 STAT ----
    out = bytearray(b'PAC ' + struct.pack('<I', len(ients)))
    databuf = bytearray()
    for eid, off, size in ients:
        body = replace[eid] if eid in replace else blk[hdr + off:hdr + off + size]
        while len(databuf) % 4:
            databuf.append(0)
        out += struct.pack('<H', eid)
        out += struct.pack('<I', len(databuf))[:3]
        out += struct.pack('<I', len(body))[:3]
        databuf += body
    out += databuf
    if len(out) < esz:
        out += b'\x00' * (esz - len(out))
    assert len(out) == esz, '条目大小必须不变 %d != %d' % (len(out), esz)

    if not os.path.exists(newbin):
        import shutil
        shutil.copyfile(binp, newbin)
    t27.write_pac_region(newbin, lba0, eoff, bytes(out))
    print('已写回 %d 个字块 -> %s' % (len(replace), os.path.basename(newbin)))

    # ---- 回读验证 ----
    img2 = m.DiscImage(newbin)
    pac2 = img2.read_extent(lba0, fsize)
    img2.close()
    blk2 = pac2[eoff:eoff + esz]
    hdr2, ients2 = m.pac_parse(blk2)
    ok = 0
    for eid, off, size in ients2:
        body2 = blk2[hdr2 + off:hdr2 + off + size]
        data2, _ = b.decompress_bpe_block(body2)
        if eid in replace and body2 == replace[eid]:
            ok += 1
        elif eid not in replace:
            o0 = next(e[1] for e in ients if e[0] == eid)
            s0 = next(e[2] for e in ients if e[0] == eid)
            if body2 == blk[hdr + o0:hdr + o0 + s0]:
                ok += 1
    print('回读验证: %d/%d 子块一致 %s' %
          (ok, len(ients2), '✓' if ok == len(ients2) else '★有出入'))

    # ---- 对比图 ----
    S = 6
    CW = 2 * (16 * S) + 60
    CH = 16 * S * 3 + 44
    cols = 4
    rows = (len(panels) + cols - 1) // cols
    sheet = Image.new('RGB', (cols * CW + 30, rows * CH + 70), (16, 16, 20))
    ds = ImageDraw.Draw(sheet)
    ft = ImageFont.truetype(FONT_PATH, 18)
    fl = ImageFont.truetype(FONT_PATH, 13)
    ds.text((24, 12), 'STAT 小字块 · 原版（左） vs 汉化（右），已写入镜像', font=ft, fill=(255, 230, 120))
    for k, (eid, txt, oidx, nidx, clut, w, h) in enumerate(panels):
        gx, gy = k % cols, k // cols
        x0, y0 = 30 + gx * CW, 56 + gy * CH
        sc = max(1, 96 // max(w, h))
        for j, (idxx, tag) in enumerate(((oidx, '原'), (nidx, '汉'))):
            im = Image.new('RGB', (w, h))
            im.putdata([((clut[v] & 31) << 3, ((clut[v] >> 5) & 31) << 3,
                         ((clut[v] >> 10) & 31) << 3) for row in idxx for v in row])
            th = im.resize((w * sc, h * sc), Image.NEAREST)
            sheet.paste(th, (x0 + j * (w * sc + 14), y0))
            ds.text((x0 + j * (w * sc + 14), y0 + h * sc + 2), tag, font=fl, fill=(170, 210, 255))
        dx = x0 + 2 * (w * sc + 14) + 6
        ds.text((dx, y0), 'STAT_%d' % eid, font=fl, fill=(200, 200, 200))
        ds.text((dx, y0 + 20), '-> %s' % txt, font=fl, fill=(160, 255, 170))
    cmp_path = os.path.join(OUTDIR, '小字块对比.png')
    sheet.save(cmp_path)
    print('对比图 -> %s' % cmp_path)
    return 0


if __name__ == '__main__':
    sys.exit(main())
