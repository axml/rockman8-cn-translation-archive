#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""90_LoadImage全量监听8e读取.py —— 判读 8e 存档，一次定案

★ 8d（87/88 号）实测开机动画卡死：根因是 MIPS I load delay slot 未补 nop，
  导致计数/槽索引错乱、`sw` 写飞踩坏 GPU 命令链表。8e（89 号生成器）已
  用标签汇编器补齐所有延迟槽。本读取器**带版本识别**，会拒绝 8d 存档。

用法: python 90_LoadImage全量监听8e读取.py <存档.sav>

输出：
  A 镜像识别（拿错存档会拒绝）
  B 计数：总调用 / 首批写入 / 字库页命中
  C 首批 96 条（无过滤）的 RECT 分布
  D ★字库页槽：x<256&&y<300 的调用，标出 rect=(0,32,0x40,0xE0)
  E 若抓到字库上传：dump 数据源 a1 在存档 RAM 的内容，与光盘 COMNCHAR
    字库逐字节比对，确认 a1 之后是否还有 PAC 连续数据（决定"扩数据源"）
  F 判读结论

★ 8d 记录区虽按 0x800D9000 物理偏移读取，但游戏侧写入走 kseg1
  (0xA00D9000) 非缓存镜像，写直达主存，存档一定可见。8c 用的是带缓存的
  0x800Dxxxx，其 head=0 结论已降级为「待复核」，不能作为判死依据。
"""
import struct
import sys
import importlib.util as _u
from collections import Counter

import zstandard as zstd

HOOK_VA = 0x800D53E4
CAVE_VA = 0x800D8464
REC_VA = 0x800D9000
FONT_SLOT = REC_VA + 0x100
FIRST_SLOT = REC_VA + 0x300
NFONT, NFIRST = 32, 96
V7 = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'


def load_ram(p):
    d = open(p, 'rb').read()
    pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
    if pos < 0:
        raise SystemExit('找不到 zstd 帧，不是 DuckStation 即时存档')
    dc = zstd.ZstdDecompressor()
    o = dc.decompressobj()
    o.decompress(d[pos:pos + 8 * 1024 * 1024])
    blob = dc.decompressobj().decompress(o.unused_data[:64 * 1024 * 1024])
    return blob[0x1A62:0x1A62 + 0x200000]


def seg(ram, va, n):
    o = va - 0x80000000
    return ram[o:o + n] if 0 <= o < len(ram) else b''


def dec_slots(ram, base, n):
    b = seg(ram, base, n * 16)
    out = []
    for i in range(n):
        xy, wh, src, ra = struct.unpack_from('<4I', b, i * 16)
        if xy == wh == src == ra == 0:
            continue
        x, y = xy & 0xFFFF, (xy >> 16) & 0xFFFF
        w, h = wh & 0xFFFF, (wh >> 16) & 0xFFFF
        out.append((i, x, y, w, h, src, ra))
    return out


def read_font():
    spec = _u.spec_from_file_location('sc', '99_公共/工具/35_文本区全盘扫描.py')
    sc = _u.module_from_spec(spec)
    spec.loader.exec_module(sc)
    sc.BIN = V7
    files = {n: (l, s) for n, l, s in sc.list_files()}
    lba, sz = files['STDATA/COMNCHAR.PAC']
    return sc.read_at(sc.BIN, lba, sz)[0x2B000:0x2B000 + 0x7000]


def main():
    sav = sys.argv[1]
    ram = load_ram(sav)
    print('== A 镜像识别 ==')
    hook = struct.unpack('<I', seg(ram, HOOK_VA, 4))[0]
    expect = (0x02 << 26) | ((CAVE_VA >> 2) & 0x03FFFFFF)
    print('  0x%08x = 0x%08x (期望 j 0x%08x)' % (HOOK_VA, hook, CAVE_VA))
    if hook != expect:
        print('  ✗ 不是 8d/8e 镜像的存档，拒绝判读')
        return
    cave_first = struct.unpack('<I', seg(ram, CAVE_VA, 4))[0]
    print('  洞首 = 0x%08x %s' % (cave_first,
          'OK' if cave_first == 0x27BDFFC0 else '★洞被抹，看防崩钉是否生效'))
    # ★版本识别：8e 在第 1 条 lw 后补了 nop（洞 +0x14 为 0）；
    #   8d 该处是 addiu t2,t1,1 (0x24420001)，且其存档槽数据错乱不可用。
    delay_nop = struct.unpack('<I', seg(ram, CAVE_VA + 0x14, 4))[0]
    if delay_nop != 0:
        print('  ✗ 0x%08x = 0x%08x → lw 后无 nop = **8d 死机版**存档，' %
              (CAVE_VA + 0x14, delay_nop))
        print('    8d 因 MIPS load delay 导致记录错乱并卡死，拒绝判读；请用 8e 存档')
        return
    # 二次防呆：8e 首批槽第 0 字应是真实 RECT，不能是槽基址本身
    slot0 = struct.unpack('<I', seg(ram, FIRST_SLOT, 4))[0]
    if slot0 in (0xA00D9300, 0x800D9300, 0xA00D9100, 0x800D9100):
        print('  ✗ 槽[0] = 槽基址 0x%08x → 仍是 load delay 旧值，拒绝判读' % slot0)
        return
    print('  → ★ 是 8e 修复版镜像（延迟槽已补齐）')

    print('\n== B 计数 ==')
    total, fh, ph, _ = struct.unpack('<4I', seg(ram, REC_VA, 16))
    print('  LoadImage 总调用次数 = %d' % total)
    print('  首批槽已写 = %d / %d' % (min(fh, NFIRST), NFIRST))
    print('  字库页槽已写 = %d / %d' % (min(ph, NFONT), NFONT))

    print('\n== C 首批槽（无过滤，按调用序）==')
    first = dec_slots(ram, FIRST_SLOT, NFIRST)
    cnt = Counter((x, y, w, h) for _, x, y, w, h, _, _ in first)
    print('  有效记录 %d 条，RECT 尺寸分布（前 12）:' % len(first))
    for (x, y, w, h), n in cnt.most_common(12):
        print('    (x=%3d,y=%3d,w=%3d,h=%3d) × %d' % (x, y, w, h, n))
    print('  前 12 条明细:')
    for i, x, y, w, h, src, ra in first[:12]:
        print('    #%2d (%3d,%3d,%3d,%3d) src=0x%08x ra=0x%08x' %
              (i, x, y, w, h, src, ra))

    print('\n== D ★字库页槽 (x<256, y<300) ==')
    font = dec_slots(ram, FONT_SLOT, NFONT)
    exact = []
    if not font:
        print('  （空）')
    for i, x, y, w, h, src, ra in font:
        mark = ''
        if x == 0 and y == 32 and w in (0x40, 0x80) and h in (0xE0, 0xF0):
            mark = '  ★★★ 字库上传实锤'
            exact.append((src, ra, w, h))
        print('  #%2d (x=%3d,y=%3d,w=%3d,h=%3d) src=0x%08x ra=0x%08x%s' %
              (i, x, y, w, h, src, ra, mark))

    print('\n== E 数据源取证 ==')
    if not exact:
        print('  未抓到 (0,32,0x40,0xE0) 形态的上传 → 无法验证数据源')
    else:
        src, ra, w, h = exact[0]
        print('  字库调用 src=0x%08x  ra=0x%08x  (w=%d,h=%d)' % (src, ra, w, h))
        if 0x80000000 <= src < 0x80200000:
            disk = read_font()
            got = seg(ram, src, 0x7000)
            same = sum(1 for a, b in zip(got, disk) if a == b)
            print('  RAM[src..+0x7000] 与光盘字库逐字节相同 = %d / %d (%.1f%%)' %
                  (same, len(disk), 100.0 * same / max(1, len(disk))))
            after = seg(ram, src + 0x7000, 0x8000)
            print('  src+0x7000 之后 32768B：非零 %d B' %
                  sum(1 for x in after if x))
            print('  前 32B: %s' % after[:32].hex())
            disk_pac_after = None
            try:
                spec = _u.spec_from_file_location('sc', '99_公共/工具/35_文本区全盘扫描.py')
                sc = _u.module_from_spec(spec)
                spec.loader.exec_module(sc)
                sc.BIN = V7
                files = {n: (l, s) for n, l, s in sc.list_files()}
                pac = sc.read_at(sc.BIN, *files['STDATA/COMNCHAR.PAC'])
                disk_pac_after = pac[0x2B000 + 0x7000:0x2B000 + 0xF000]
                same2 = sum(1 for a, b in zip(after, disk_pac_after) if a == b)
                print('  与光盘 PAC 字库之后 0x8000B 相同 = %d / %d (%.1f%%)' %
                      (same2, len(disk_pac_after),
                       100.0 * same2 / max(1, len(disk_pac_after))))
            except Exception as e:
                print('  （光盘 PAC 比对失败: %s）' % e)
        else:
            print('  src 不在 RAM 范围内，异常')

    print('\n== F 判读 ==')
    print('  （本版记录走 kseg1 非缓存写入，存档里「全零」= 真没写，不是缓存滞留）')
    if total == 0:
        print('  总调用=0 → LoadImage 入口钩未生效，检查镜像是否加载正确')
    elif exact:
        print('  ★ 字库确实经 LoadImage 上传 → 7v 的「命中 0」是前置过滤误杀。')
        print('    下一步：拿 ra 反汇编加载链；把扩展字模接在数据源之后，')
        print('    在钩子里追加 3 次 LoadImage 调用，把 VRAM 空闲区')
        print('    x半字384~575×y0~255 填满（每块 64半字×224行 = 224 格）。')
    elif font:
        print('  有字库页调用但形态不符 → 按 D 节实际 RECT 反推上传矩形')
    else:
        print('  ★ 无过滤下字库页命中仍为 0 → LoadImage 判死。')
        print('    字库走第三条通道（开机绘图链表上传包），转自建 OT 包路线。')
    print('  注：8d 虽卡死，但存档里确实读到 kseg1 写入的 total=11')
    print('      → kseg1 口径有效，8c 用 kseg0 的 head=0 更可能是真阴性。')
    print('      若本版 total>0 而字库页命中仍为 0，仍应用 kseg1 重做 8c 彻底排除。')


if __name__ == '__main__':
    main()
