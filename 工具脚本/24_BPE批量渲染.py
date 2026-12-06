# -*- coding: utf-8 -*-
"""
24_BPE批量渲染.py —— 批量解压整张盘的 BPE 块并生成 PNG + 缩略图拼版

用法：
    python tools/24_BPE批量渲染.py 1            # 处理 Disc1
    python tools/24_BPE批量渲染.py 1 DTPAC.PAC  # 只处理某个容器
产出：
    02_双界仪/06_PS1侦察/BPE渲染_DiscN/<容器>_<条目>_<块>.png
    02_双界仪/06_PS1侦察/BPE渲染_DiscN/拼版_XX.png       （每张 8x8 个缩略图，便于人工筛查）
"""
import os
import sys
import struct
import importlib.util

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from importlib import util as _u

def _load(name, fname):
    spec = _u.spec_from_file_location(name, os.path.join(ROOT, 'tools', fname))
    m = _u.module_from_spec(spec); spec.loader.exec_module(m)
    return m

m21 = _load('u21', '21_PS1解包.py')
m22 = _load('u22', '22_BPE解压.py')
m23 = _load('u23', '23_TIM渲染.py')


def main():
    disc = sys.argv[1] if len(sys.argv) > 1 else '1'
    only = sys.argv[2].upper() if len(sys.argv) > 2 else None
    import glob, re
    romdir = m21.ROMDIR
    img = None
    for name in sorted(os.listdir(romdir)):
        d = os.path.join(romdir, name)
        if os.path.isdir(d) and re.search(r'Disc\s*%s' % disc, name, re.I):
            bins = glob.glob(os.path.join(d, '*.bin'))
            img = m21.DiscImage(bins[0])
            break
    if img is None:
        print('找不到 Disc%s' % disc); return 1

    files = m21.iso_walk(img, struct.unpack('<I', img.iso_block(16)[158:162])[0],
                         struct.unpack('<I', img.iso_block(16)[166:170])[0], '', [])
    outdir = os.path.join(m21.OUTDIR, 'BPE渲染_Disc%s' % disc)
    os.makedirs(outdir, exist_ok=True)

    thumbs = []   # (标签, PIL Image)
    from PIL import Image, ImageDraw
    total = ok = fail = nontim = 0
    for fpath, lba, fsize in files:
        base = os.path.basename(fpath).upper()
        if not base.endswith('.PAC'):
            continue
        if only and base != only:
            continue
        data = img.read_extent(lba, fsize)
        ents = m21.dpac_parse(data)
        if not ents:
            continue
        for name, off, sz in ents:
            name = name.rstrip('\x00 ')
            blk = data[off:off + sz]
            r = m21.pac_parse(blk)
            if not r:
                continue
            hdr, ients = r
            for eid, o, s in ients:
                body = blk[hdr + o:hdr + o + s]
                total += 1
                if body[:4] != b'BPE ':
                    nontim += 1
                    continue
                try:
                    dec, _ = m22.decompress_bpe_block(body)
                    tim = m23.parse_tim(dec)
                    if not tim:
                        nontim += 1
                        continue
                    png = os.path.join(outdir, '%s_%s_%03d.png' % (base, name, eid))
                    w, h = m23.tim_to_png(tim, png)
                    ok += 1
                    t = Image.open(png).convert('RGB')
                    t.thumbnail((120, 120))
                    thumbs.append(('%s_%s_%03d' % (base[:4], name[:5], eid), t))
                except Exception as e:
                    fail += 1
                    print('  失败 %s/%s/%d: %s' % (base, name, eid, e))
    img.close()
    print('子块总数 %d | TIM渲染成功 %d | 非BPE/TIM %d | 失败 %d' % (total, ok, nontim, fail))

    # 拼版：每页 8x8
    per = 64
    pages = (len(thumbs) + per - 1) // per
    for pg in range(pages):
        sheet = Image.new('RGB', (8 * 130, 8 * 148), (32, 32, 32))
        dr = ImageDraw.Draw(sheet)
        for i, (label, t) in enumerate(thumbs[pg*per:(pg+1)*per]):
            x = (i % 8) * 130 + 5
            y = (i // 8) * 148 + 5
            sheet.paste(t, (x + (120 - t.width) // 2, y + (120 - t.height) // 2))
            dr.text((x, y + 124), label, fill=(255, 255, 120))
        p = os.path.join(outdir, '拼版_%02d.png' % pg)
        sheet.save(p)
        print('拼版 -> %s' % os.path.relpath(p, ROOT))
    return 0


if __name__ == '__main__':
    sys.exit(main())
