# -*- coding: utf-8 -*-
"""
28_状态屏汉化.py —— 批量汉化状态屏 7 条技法石碑（STAT_011~017）

在 27_写回试验.py 的闭环基础上升级为批量：
  解码 -> 自动检测文字区(bbox) -> 擦除(纹理回填) -> 按原排版重绘简体 ->
  重编码 -> PAC 批量重排 -> 写回试验版镜像 -> 回读验证 -> 前后对比图

原版排版规律（实测）：
  文字顶部对齐 y≈37，字距 step≈17px，字号≈16px，笔画=索引9 边缘=索引4
  2字词不占满整条，只往下排 2 格。

用法：
    python tools/28_状态屏汉化.py
产出：
    02_双界仪/07_试验版/（镜像更新）  02_双界仪/07_试验版/状态屏对比.png
"""
import os
import re
import sys
import glob
import struct
import importlib.util
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTDIR = os.path.join(ROOT, '02_双界仪/07_试验版')
FONT_PATH = r'C:\Windows\Fonts\simhei.ttf'

TRANSLATE = {
    11: '打击攻击',
    12: '旺气攻击',
    13: '对打击防御',
    14: '对衰气防御',
    15: '结界',
    16: '封阵符',
    17: '跳跃',
}

DARK = {4, 6, 7, 9, 15}          # 亮度<=56 的索引（笔画及其边缘）
INK, EDGE = 9, 4
SCAN = dict(y0=30, y1=122, x0=28, x1=42)   # 文字检测窗口（避开石碑轮廓暗边）
# 原版排版规律（7 块实测）：顶部对齐 y≈37，步距≈17，字号≈16，中线 x≈36
LAYOUT = dict(y0=37, step=17.0, size=16, cx=36)
ERASE_BOX = (26, 32, 45, 126)     # 统一擦除区 x0,y0,x1(开),y1(开)
BAND = (124, 150)                 # 干净纹理源带（擦除回填用）


def load(rel, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def detect_bbox(idx):
    """检测文字区 bbox（在检测窗口内的暗像素范围）"""
    ys, xs = [], []
    for y in range(SCAN['y0'], SCAN['y1']):
        for x in range(SCAN['x0'], SCAN['x1']):
            if idx[y][x] in DARK:
                ys.append(y); xs.append(x)
    return min(xs), min(ys), max(xs), max(ys)


def erase(idx):
    """统一区域擦除，用下方纹理带逐列回填"""
    x0, y0, x1, y1 = ERASE_BOX
    b0, b1 = BAND
    for y in range(y0, y1):
        sy = b0 + (y - y0) % (b1 - b0)
        for x in range(x0, x1):
            idx[y][x] = idx[sy][x]


def draw(idx, chars):
    """固定排版重绘：顶部对齐，等步距，x 居中"""
    n = len(chars)
    font = ImageFont.truetype(FONT_PATH, LAYOUT['size'])
    cx, y = LAYOUT['cx'], float(LAYOUT['y0'])
    step = LAYOUT['step']
    for ch in chars:
        mask = Image.new('L', (64, 64), 0)
        ImageDraw.Draw(mask).text((16, 16), ch, font=font, fill=255)
        bb = mask.getbbox()
        mask = mask.crop(bb)
        mp = mask.load()
        px = cx - mask.width // 2
        py = int(y + (step - mask.height) // 2)
        for yy in range(mask.height):
            for xx in range(mask.width):
                v = mp[xx, yy]
                if v >= 140:
                    idx[py + yy][px + xx] = INK
                elif v >= 60:
                    idx[py + yy][px + xx] = EDGE
        y += step


def render_rgb(idx, clut, S=4):
    im = Image.new('RGB', (48 * S, 176 * S))
    d = ImageDraw.Draw(im)
    for y in range(176):
        for x in range(48):
            v = idx[y][x]
            c = clut[v] if v < len(clut) else 0
            d.rectangle([x * S, y * S, x * S + S - 1, y * S + S - 1],
                        fill=((c & 31) << 3, ((c >> 5) & 31) << 3, ((c >> 10) & 31) << 3))
    return im


def main():
    m = load(os.path.join('tools', '21_PS1解包.py'), 'unpack21')
    b = load(os.path.join('tools', '22_BPE解压.py'), 'bpe22')
    b26 = load(os.path.join('tools', '26_BPE打包.py'), 'bpe26')
    t27 = load(os.path.join('tools', '27_写回试验.py'), 'w27')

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
    blk = pac_all[eoff:eoff + esz]
    ents = m.pac_parse(blk)
    hdr, ients = ents

    # ---- 逐块改图 ----
    replace = {}
    panels = []          # (eid, 原图, 新图)
    for eid, o, s in ients:
        if eid not in TRANSLATE:
            continue
        body = blk[hdr + o:hdr + o + s]
        data, _ = b.decompress_bpe_block(body)
        idx, clut, meta = t27.tim_to_indices(data)
        orig = render_rgb(idx, clut)

        box = detect_bbox(idx)
        erase(idx)
        draw(idx, TRANSLATE[eid])
        new_tim = t27.indices_to_tim(idx, meta)
        assert len(new_tim) == len(data), 'STAT_%d 重建大小不符' % eid
        nb, st = b26.make_bpe_block(new_tim, 256)
        replace[eid] = nb
        panels.append((eid, orig, render_rgb(idx, clut)))
        print('STAT_%-3d %-6s bbox x%d..%d y%d..%d  块 %d -> %d 字节 (%+d)' %
              (eid, TRANSLATE[eid], box[0], box[2], box[1], box[3],
               len(body), len(nb), len(nb) - len(body)))

    # ---- 重组并写回 ----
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

    newbin = os.path.join(OUTDIR, 'Soukaigi (Japan) (Disc 1) [汉化试验].bin')
    if not os.path.exists(newbin):
        import shutil
        shutil.copyfile(binp, newbin)
    try:
        t27.write_pac_region(newbin, lba0, eoff, bytes(out))
    except PermissionError:
        sys.exit('写入失败：试验版镜像正被占用（模拟器可能还开着加载了它）。'
                 '请先在模拟器里退出/换碟，关闭对该 BIN 的占用后重新运行本脚本。')
    print('\n已写回 %d 个字块 -> %s' % (len(replace), os.path.basename(newbin)))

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
    print('回读验证: %d/%d 子块一致 %s' % (ok, len(ients2), '✓' if ok == len(ients2) else '★有出入'))

    # ---- 对比图 ----
    S = 4
    pw, ph = 48 * S, 176 * S
    W = 40 + 7 * (pw + 24)
    H = 90 + ph * 2 + 70
    sheet = Image.new('RGB', (W, H), (18, 18, 22))
    ds = ImageDraw.Draw(sheet)
    ft = ImageFont.truetype(FONT_PATH, 20)
    fl = ImageFont.truetype(FONT_PATH, 15)
    ds.text((30, 14), '双界仪 状态屏石碑 · 原版 vs 汉化（已写入镜像，实机可验）',
            font=ft, fill=(255, 230, 120))
    ds.text((30, 48), '原版（日文）', font=fl, fill=(150, 210, 255))
    ds.text((30, 60 + ph + 16), '汉化（简体，黑体过渡字）', font=fl, fill=(150, 255, 170))
    x = 40
    for eid, oim, nim in panels:
        sheet.paste(oim, (x, 66))
        sheet.paste(nim, (x, 66 + ph + 40))
        ds.text((x, 66 + ph * 2 + 48), 'STAT_%d' % eid, font=fl, fill=(200, 200, 200))
        x += pw + 24
    cmp_path = os.path.join(OUTDIR, '状态屏对比.png')
    sheet.save(cmp_path)
    print('对比图 -> %s' % cmp_path)
    return 0


if __name__ == '__main__':
    sys.exit(main())
