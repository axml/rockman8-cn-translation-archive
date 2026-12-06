# -*- coding: utf-8 -*-
"""
23_TIM渲染.py —— 把 BPE 解压出的 TIM 图像渲染成 PNG

《双界仪》BPE 展开后是标准 TIM：
    u32 魔数 0x10, u32 flags (bit0-2=色深 0:4bpp 1:4bppCLUT? 2:8bpp 3:16bpp, bit3=有CLUT)
    [CLUT 块] u32 大小, u16 x,y, u16 w,h, 调色板 u16...
    [图像块]  u32 大小, u16 x,y, u16 w,h, 像素...

用法：
    python tools/23_TIM渲染.py <bin文件或目录> [输出目录]
"""
import os
import sys
import struct

def parse_tim(data):
    magic, flags = struct.unpack('<II', data[:8])
    if magic != 0x10:
        return None
    bpp = flags & 7
    off = 8
    clut = None
    if flags & 8:
        size, = struct.unpack('<I', data[off:off+4])
        x, y, w, h = struct.unpack('<4H', data[off+4:off+12])
        n = (size - 12) // 2
        clut = struct.unpack('<%dH' % n, data[off+12:off+12+n*2])
        off += size
    size, = struct.unpack('<I', data[off:off+4])
    ix, iy, iw, ih = struct.unpack('<4H', data[off+4:off+12])
    pixels = data[off+12:off+size]
    return dict(bpp=bpp, clut=clut, ix=ix, iy=iy, iw=iw, ih=ih, pixels=pixels)


def tim_to_png(tim, out_path):
    from PIL import Image
    bpp = tim['bpp']
    clut = tim['clut']
    iw, ih = tim['iw'], tim['ih']
    px = tim['pixels']

    def rgb555(v):
        r = (v & 31) << 3; g = ((v >> 5) & 31) << 3; b = ((v >> 10) & 31) << 3
        return (r, g, b)

    if bpp <= 1:      # 4bpp
        real_w = iw * 4
        img = Image.new('P', (real_w, ih))
        pal = []
        for i in range(256):
            if clut and i < len(clut):
                pal.extend(rgb555(clut[i]))
            else:
                pal.extend((0, 0, 0))
        img.putpalette(pal)
        buf = bytearray(real_w * ih)
        for row in range(ih):
            line = px[row*iw*2:(row+1)*iw*2]
            for col in range(real_w):
                byte = line[col // 2]
                buf[row*real_w + col] = (byte & 0xF) if col % 2 == 0 else (byte >> 4)
        img.putdata(buf)
    elif bpp == 2:    # 8bpp
        real_w = iw * 2
        img = Image.new('P', (real_w, ih))
        pal = []
        for i in range(256):
            if clut and i < len(clut):
                pal.extend(rgb555(clut[i]))
            else:
                pal.extend((0, 0, 0))
        img.putpalette(pal)
        img.putdata(px[:real_w*ih])
    else:             # 16bpp 直色
        real_w = iw
        img = Image.new('RGB', (real_w, ih))
        data16 = struct.unpack('<%dH' % (len(px)//2), px[:len(px)//2*2])
        img.putdata([rgb555(v) for v in data16[:real_w*ih]])
    img.save(out_path)
    return img.size


def main():
    target = sys.argv[1]
    outdir = sys.argv[2] if len(sys.argv) > 2 else os.path.dirname(target)
    paths = []
    if os.path.isdir(target):
        for f in sorted(os.listdir(target)):
            if f.lower().endswith('.bin'):
                paths.append(os.path.join(target, f))
    else:
        paths = [target]
    for p in paths:
        data = open(p, 'rb').read()
        tim = parse_tim(data)
        if not tim:
            print('%-40s 不是 TIM（魔数 %s）' % (os.path.basename(p), data[:4].hex()))
            continue
        out = os.path.join(outdir, os.path.splitext(os.path.basename(p))[0] + '.png')
        try:
            w, h = tim_to_png(tim, out)
            print('%-40s %dbpp CLUT=%s  VRAM(%d,%d) %dx%d -> %s'
                  % (os.path.basename(p), 4 if tim['bpp'] <= 1 else tim['bpp']*8,
                     len(tim['clut']) if tim['clut'] else 0,
                     tim['ix'], tim['iy'], tim['iw'], tim['ih'],
                     os.path.relpath(out, os.getcwd())))
        except Exception as e:
            print('%-40s 渲染失败: %s' % (os.path.basename(p), e))


if __name__ == '__main__':
    main()
