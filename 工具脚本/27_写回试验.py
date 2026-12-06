# -*- coding: utf-8 -*-
"""
27_写回试验.py —— 汉化闭环试验：改一张游戏内的图 → 重新打包 → 写回光盘镜像

改动对象：Disc1 DTPAC.PAC -> STAT 条目 -> 子块 11（状态屏石碑条「打撃攻撃」）
改成：    竖排简体「打击攻击」（笔画用原字同款近黑索引 9，边缘用深灰索引 4）

技术要点
--------
* BPE 重编码：tools/26_BPE打包.py（贪心字节对，与主程序解码器对称）
* 原地重排：STAT 条目尾部有 2606 字节空闲，重编码膨胀约 +5% 放得下，
  因此 DPAC 条目表、扇区布局、ISO9660 全部不动，只覆盖 STAT 条目内部
* 不碰原始镜像：复制一份到 02_双界仪/07_试验版/ 再改

用法：
    python tools/27_写回试验.py            # 全流程：改图+打包+写回+验证
产出：
    02_双界仪/07_试验版/Soukaigi (Japan) (Disc 1) [汉化试验].bin/.cue
    02_双界仪/07_试验版/验证对比.png
"""
import os
import re
import sys
import glob
import struct
import shutil
import importlib.util
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTDIR = os.path.join(ROOT, '02_双界仪/07_试验版')
FONT_PATH = r'C:\Windows\Fonts\simhei.ttf'

TARGET_ENTRY = 'STAT'
TARGET_ID = 11
NEW_TEXT = '打击攻击'

INK = 9        # 笔画索引（近黑 RGB 8,8,8，与原字一致）
EDGE = 4       # 笔画边缘索引（深灰 RGB 24,24,24，模拟毛笔过渡）
ERASE = dict(y0=34, y1=109, x0=27, x1=46)          # 擦除区（含右缘前收笔）
BAND = dict(y0=112, y1=148)                        # 干净纹理带（擦除用）


def load(rel, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------ TIM 索引层
def tim_to_indices(data):
    """展开数据 -> (idx[行][列], clut, 元信息)"""
    flags, = struct.unpack('<I', data[4:8])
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
    assert flags & 7 == 0, '只实现了 4bpp'
    real_w = iw * 4
    rowb = iw * 2
    idx = []
    for row in range(ih):
        line = px[row * rowb:(row + 1) * rowb]
        idx.append([(line[c // 2] & 0xF) if c % 2 == 0 else (line[c // 2] >> 4)
                    for c in range(real_w)])
    meta = dict(head=data[:p + 12], iw=iw, ih=ih, pix_off=p + 12)
    return idx, clut, meta


def indices_to_tim(idx, meta):
    """索引图 -> 完整 TIM 字节（头与 CLUT 原样保留，只重写像素）"""
    iw, ih = meta['iw'], meta['ih']
    out = bytearray(meta['head'])
    for y in range(ih):
        row = idx[y]
        for bx in range(iw * 2):                 # 每行 iw*2 字节，1 字节 = 2 像素
            out.append(((row[bx * 2 + 1] & 0xF) << 4) | (row[bx * 2] & 0xF))
    return bytes(out)


# ------------------------------------------------------------ 改图
def erase_text(idx):
    """擦掉原字：用下方干净纹理带逐列回填（保持石纹与右缘暗边）"""
    y0, y1 = ERASE['y0'], ERASE['y1']
    x0, x1 = ERASE['x0'], ERASE['x1']
    b0, b1 = BAND['y0'], BAND['y1']
    span = b1 - b0
    for y in range(y0, y1):
        sy = b0 + (y - y0) % span
        for x in range(x0, x1):
            idx[y][x] = idx[sy][x]


def draw_text(idx, chars):
    """竖排画简体字：字体渲染成掩码，>=140 为笔画，>=60 为深灰边缘"""
    font = ImageFont.truetype(FONT_PATH, 16)
    y0, y1 = ERASE['y0'], ERASE['y1']
    x0, x1 = ERASE['x0'], ERASE['x1']
    cx = (x0 + x1) // 2
    step = (y1 - y0) // len(chars)
    for i, ch in enumerate(chars):
        mask = Image.new('L', (32, 32), 0)
        ImageDraw.Draw(mask).text((4, 4), ch, font=font, fill=255)
        bb = mask.getbbox()
        mask = mask.crop(bb)
        mp = mask.load()
        ox = cx - mask.width // 2
        oy = y0 + i * step + (step - mask.height) // 2
        for yy in range(mask.height):
            for xx in range(mask.width):
                v = mp[xx, yy]
                if v >= 140:
                    idx[oy + yy][ox + xx] = INK
                elif v >= 60:
                    idx[oy + yy][ox + xx] = EDGE
    return step


# ------------------------------------------------------------ PAC 重组
def repack_pac(blk, ents, replace_id, new_body):
    """重建 PAC 容器：替换指定子块，其余原样，子块间 4 字节对齐。"""
    hdr, ients = ents
    out = bytearray(b'PAC ' + struct.pack('<I', len(ients)))
    data = bytearray()
    placed = []
    for eid, off, size in ients:
        body = new_body if eid == replace_id else blk[hdr + off:hdr + off + size]
        while len(data) % 4:
            data.append(0)
        placed.append((eid, len(data), len(body)))
        data += body
    for eid, off, size in placed:
        out += struct.pack('<H', eid)
        out += struct.pack('<I', off)[:3]
        out += struct.pack('<I', size)[:3]
    out += data
    return bytes(out)


# ------------------------------------------------------------ 镜像写回
def write_pac_region(bin_path, lba0, pac_off, data):
    """把 PAC 内偏移 pac_off 起的数据写进 BIN（跨扇区按 2048 用户块切分）。"""
    with open(bin_path, 'r+b') as f:
        pos = 0
        while pos < len(data):
            P = pac_off + pos
            sec, in_off = divmod(P, 2048)
            n = min(2048 - in_off, len(data) - pos)
            f.seek((lba0 + sec) * 2352 + 24 + in_off)
            f.write(data[pos:pos + n])
            pos += n


def read_pac_region(bin_path, lba0, pac_off, length):
    with open(bin_path, 'rb') as f:
        out = bytearray()
        pos = 0
        while pos < length:
            P = pac_off + pos
            sec, in_off = divmod(P, 2048)
            n = min(2048 - in_off, length - pos)
            f.seek((lba0 + sec) * 2352 + 24 + in_off)
            out += f.read(n)
            pos += n
    return bytes(out)


# ------------------------------------------------------------ 主流程
def main():
    m = load(os.path.join('tools', '21_PS1解包.py'), 'unpack21')
    b = load(os.path.join('tools', '22_BPE解压.py'), 'bpe22')
    b26 = load(os.path.join('tools', '26_BPE打包.py'), 'bpe26')

    binp = None
    for name in sorted(os.listdir(m.ROMDIR)):
        d = os.path.join(m.ROMDIR, name)
        if os.path.isdir(d) and re.search(r'Disc\s*1', name, re.I):
            binp = glob.glob(os.path.join(d, '*.bin'))[0]
            break
    print('源镜像:', os.path.basename(binp))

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
    print('DTPAC.PAC lba=%d size=%d' % (lba0, fsize))

    dpac = {n.rstrip('\x00 '): (o, s) for n, o, s in m.dpac_parse(pac_all)}
    eoff, esz = dpac[TARGET_ENTRY]
    blk = pac_all[eoff:eoff + esz]
    ents = m.pac_parse(blk)
    hdr, ients = ents
    tgt = next(e for e in ients if e[0] == TARGET_ID)
    body = blk[hdr + tgt[1]:hdr + tgt[1] + tgt[2]]
    _p, _u = struct.unpack('<2I', body[8:16])
    print('原块: %d 字节  BPE 载荷 %d -> 展开 %d' % (len(body), _p, _u))

    # ---- 改图 ----
    data, used = b.decompress_bpe_block(body)
    idx, clut, meta = tim_to_indices(data)
    erase_text(idx)
    step = draw_text(idx, NEW_TEXT)
    print('改图完成: 擦除 y%d..%d x%d..%d, 竖排 %s (步距%d)' %
          (ERASE['y0'], ERASE['y1'] - 1, ERASE['x0'], ERASE['x1'] - 1, NEW_TEXT, step))

    # ---- 重编码 ----
    new_tim = indices_to_tim(idx, meta)
    assert len(new_tim) == len(data), '重建 TIM 大小不符 %d != %d' % (len(new_tim), len(data))
    new_body, st = b26.make_bpe_block(new_tim, 256)
    grow = len(new_body) - len(body)
    print('重编码: 块 %d -> %d 字节 (%+d, 表%d 数据%d 槽%d)' %
          (len(body), len(new_body), grow, st['table'], st['sym'], st['ntok']))

    last_end = max(o + s for _, o, s in ients)
    tail_free = esz - last_end
    print('条目 %d 字节, 现用 %d, 尾部空闲 %d -> %s' %
          (esz, last_end, tail_free, '放得下' if grow <= tail_free - 4 else '★超出!'))
    if grow > tail_free - 4:
        sys.exit('尾部空间不足，需要更大重排，中止')

    # ---- 重组 PAC 并写回 ----
    os.makedirs(OUTDIR, exist_ok=True)
    with open(os.path.join(OUTDIR, '备份_STAT条目_原版.bin'), 'wb') as fo:
        fo.write(blk)
    new_blk = repack_pac(blk, ents, TARGET_ID, new_body)
    if len(new_blk) < esz:                       # 尾部空闲区补零，条目大小不变
        new_blk += b'\x00' * (esz - len(new_blk))
    assert len(new_blk) == esz, '条目大小必须不变 %d != %d' % (len(new_blk), esz)

    newbin = os.path.join(OUTDIR, 'Soukaigi (Japan) (Disc 1) [汉化试验].bin')
    if not os.path.exists(newbin):
        print('复制镜像 (%.0f MB)...' % (os.path.getsize(binp) / 1e6))
        shutil.copyfile(binp, newbin)
    write_pac_region(newbin, lba0, eoff, new_blk)
    print('已写回 -> %s' % os.path.basename(newbin))

    # ---- CUE ----
    cue = os.path.join(OUTDIR, 'Soukaigi (Japan) (Disc 1) [汉化试验].cue')
    with open(cue, 'w', encoding='utf-8-sig', newline='\r\n') as fo:
        fo.write('FILE "%s" BINARY\r\n  TRACK 01 MODE2/2352\r\n    INDEX 01 00:00:00\r\n'
                 % os.path.basename(newbin))

    # ---- 回读验证 ----
    img2 = m.DiscImage(newbin)
    pac2 = img2.read_extent(lba0, fsize)
    img2.close()
    blk2 = pac2[eoff:eoff + esz]
    ents2 = m.pac_parse(blk2)
    hdr2, ients2 = ents2
    t2 = next(e for e in ients2 if e[0] == TARGET_ID)
    body2 = blk2[hdr2 + t2[1]:hdr2 + t2[1] + t2[2]]
    data2, _ = b.decompress_bpe_block(body2)
    assert data2 == new_tim, '回读像素与写入不一致!'
    print('回读验证: 解码 %d 字节 == 写入内容 ✓' % len(data2))

    # 条目完整性：其余子块逐一比对
    diff = 0
    for eid, off, size in ients2:
        bb2 = blk2[hdr2 + off:hdr2 + off + size]
        if eid == TARGET_ID:
            continue
        orig = blk[hdr + next(e[1] for e in ients if e[0] == eid):
                   hdr + next(e[1] for e in ients if e[0] == eid) + size]
        if bb2 != orig:
            diff += 1
    print('其余 %d 个子块比对: %s' % (len(ients2) - 1, '全部一致 ✓' if diff == 0 else '★%d 个不同' % diff))

    # ---- 对比图 ----
    from PIL import Image as I
    idx2, clut2, _ = tim_to_indices(data2)
    S = 5
    def render(idxx):
        im = I.new('RGB', (48 * S, 176 * S))
        d = ImageDraw.Draw(im)
        for y in range(176):
            for x in range(48):
                v = idxx[y][x]
                c = clut2[v] if v < len(clut2) else 0
                rgb = ((c & 31) << 3, ((c >> 5) & 31) << 3, ((c >> 10) & 31) << 3)
                d.rectangle([x * S, y * S, x * S + S - 1, y * S + S - 1], fill=rgb)
        return im
    a = render(idx)
    bb = render(idx2)
    W = 48 * S * 2 + 60
    H = 176 * S + 80
    sheet = I.new('RGB', (W, H), (22, 22, 26))
    ds = ImageDraw.Draw(sheet)
    ft = ImageFont.truetype(FONT_PATH, 18)
    ds.text((20, 12), 'STAT_011 写回前（原版）', font=ft, fill=(160, 210, 255))
    ds.text((48 * S + 40, 12), '写回后（简体，已写入镜像）', font=ft, fill=(160, 255, 170))
    sheet.paste(a, (20, 50))
    sheet.paste(bb, (48 * S + 40, 50))
    cmp_path = os.path.join(OUTDIR, '验证对比.png')
    sheet.save(cmp_path)
    print('对比图 -> %s' % cmp_path)
    print('\n全部完成。用模拟器加载 02_双界仪/07_试验版 的 CUE，进游戏状态屏查看效果。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
