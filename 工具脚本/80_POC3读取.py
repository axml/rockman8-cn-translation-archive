#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""80_POC3读取.py —— POC 存档取证读取器（当前适配 POC7d 双探针）

节清单：
  A  PC0 钩 0x800C0B3C        B  LoadImage 钩 0x800D53E4
  C  派发钩址应为原版指令      D  CB_RECT/CB_DATA/监听器/环形/零区比对
  D3 VRAM 探针判读（谢格 vs 条带数据 / (0,488) 全零 / 0x66 对照组）
  E  126KB 洞其余部分          J  钩子仪表区 (0x800A0840, 5 字)
  K  LoadImage 监听环形缓冲解码

用法: python 80_POC3读取.py <存档.sav>
"""
import struct
import sys

import zstandard as zstd

RAM_OFF = 0x1A62              # blob 内 RAM 起始（poc3c 起版式）
PC0_VA = 0x800C0B3C
DISP_VA = 0x800D5E44


def load_ram(p):
    d = open(p, 'rb').read()
    pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
    dc = zstd.ZstdDecompressor()
    o = dc.decompressobj()
    o.decompress(d[pos:pos + 8 * 1024 * 1024])
    o2 = dc.decompressobj()
    blob = o2.decompress(o.unused_data[:64 * 1024 * 1024])
    return blob[RAM_OFF:RAM_OFF + 0x200000]


def load_blob(p):
    d = open(p, 'rb').read()
    pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
    dc = zstd.ZstdDecompressor()
    o = dc.decompressobj()
    o.decompress(d[pos:pos + 16 * 1024 * 1024])
    o2 = dc.decompressobj()
    return o2.decompress(o.unused_data[:64 * 1024 * 1024])


def main():
    sav = sys.argv[1]
    ram = load_ram(sav)
    blob = load_blob(sav)

    def w(va):
        return struct.unpack_from('<I', ram, va - 0x80000000)[0]

    def seg(va, n):
        return ram[va - 0x80000000: va - 0x80000000 + n]

    import importlib.util as _u
    spec = _u.spec_from_file_location('poc3', '99_公共/工具/79_动态字格POC3.py')
    poc = _u.module_from_spec(spec)
    spec.loader.exec_module(poc)
    MB = poc.MB
    RING = poc.RING_VA
    ZERO = poc.ZERO_VA

    # 重建镜像内各段期望值（POC7d+：CB_RECT+CB_DATA+监听器；模式可用 --mode 指定）
    CB_RECT = poc.CB_RECT_VA
    CB_DATA = poc.CB_DATA_VA
    LOGSTUB = poc.LOGGER_VA
    MODE = 'cb' if '--cb' in sys.argv else ('pio' if '--pio' in sys.argv else ('piggy' if '--piggy' in sys.argv else
           ('log' if '--logonly' in sys.argv else 'probe')))
    lwords, _ = poc.build_logger(CB_RECT, CB_DATA, ZERO, mode=MODE)
    print('(监听器期望模式: %s)' % MODE)
    log_img = struct.pack('<%dI' % len(lwords), *lwords)
    cb_rect_img = struct.pack('<4h', 44, 224, 4, 16)
    cb_data_img = poc.make_glyphs()
    ring_img = b'\x00' * (128 * 16)
    zero_img = b'\x00' * 4096

    print('== A PC0钩 0x%08X ==' % PC0_VA)
    exp = struct.pack('<2I', 0x08000000 | ((poc.LOADER_VA >> 2) & 0x3FFFFFF), 0)
    g = seg(PC0_VA, 8)
    print('  RAM: %s  期望 %s  %s' % (g.hex(), exp.hex(),
          'OK' if g == exp else '✗'))

    print('== B LoadImage钩 0x%08X ==' % poc.LOADIMAGE_VA)
    exp = struct.pack('<2I', 0x08000000 | ((LOGSTUB >> 2) & 0x3FFFFFF), 0)
    g = seg(poc.LOADIMAGE_VA, 8)
    print('  RAM: %s  期望 %s  %s' % (g.hex(), exp.hex(),
          'OK' if g == exp else '✗'))

    print('== C 派发钩址 0x%08X 应为原版指令 ==' % DISP_VA)
    g = seg(DISP_VA, 8)
    # ★2026-11-06 修正：原版/v7 镜像该处实为 lbu v1,0xB14C(v1)=0x8C63B14C，
    #   旧期望 0x8F63B14C(lw) 是读取器常量笔误，导致每轮假报「✗ 非原版」。
    ok = g == struct.pack('<2I', 0x3C03800E, 0x8C63B14C)
    print('  RAM: %s  %s' % (g.hex(), '原版 OK' if ok else '✗ 非原版!'))

    print('== D CB_RECT/CB_DATA/监听器/CB2~CB4/环形/零区 ==')
    print('   [7u/7v 零写入版] CB_DATA / CB2_DATA / CB4_DATA 三处应全部「一致 OK」——')
    print('   它们一致 = 本轮确实没有任何 PIO 数据戳，是花版归因的干净对照。')
    print('   [注] 零区4K 不一致属正常：7u 实证游戏自己的上传任务队列会写约 198B。')
    CB2_RECT = LOGSTUB + len(log_img)      # log_img 已是字节数（= 条数×4）
    CB2_DATA = CB2_RECT + 8
    CB4_RECT = CB2_DATA + 128                  # 7t：CB4 紧跟 CB2（CB3 移环后洞区）
    CB3_RECT = poc.CB3_RECT_VA                 # 7t：0x800A1D00（环后洞区）
    CB3_DATA = CB3_RECT + 8
    CB4_DATA = CB4_RECT + 8
    # 二次构建：带 CB2~CB4 真实地址 → 监听器期望镜像与运行时一致
    lwords, _ = poc.build_logger(CB_RECT, CB_DATA, ZERO, mode=MODE,
                                 cb2_rect_va=CB2_RECT, cb2_data_va=CB2_DATA,
                                 cb3_rect_va=CB3_RECT, cb3_data_va=CB3_DATA,
                                 cb4_rect_va=CB4_RECT, cb4_data_va=CB4_DATA)
    assert len(lwords) * 4 == len(log_img), '两次构建长度不一致'
    log_img = struct.pack('<%dI' % len(lwords), *lwords)
    cb2_rect_img = struct.pack('<4h', 96, 224, 4, 16)
    cb2_data_img = poc.make_glyphs(0x77)
    cb3_rect_img = bytes(8)                # word0 = head3 大调用计数器（运行时变化）
    cb3_data_img = bytes(128)              # 8 槽×16B 大调用记录（运行时填写）
    cb4_rect_img = struct.pack('<4h', 384, 0, 4, 16)
    cb4_data_img = poc.make_glyphs(0x88)
    for nm, va, img in (('CB_RECT', CB_RECT, cb_rect_img),
                        ('CB_DATA', CB_DATA, cb_data_img),
                        ('监听器', LOGSTUB, log_img),
                        ('CB2_RECT', CB2_RECT, cb2_rect_img),
                        ('CB2_DATA', CB2_DATA, cb2_data_img),
                        ('CB3_RECT', CB3_RECT, cb3_rect_img),
                        ('CB3_DATA', CB3_DATA, cb3_data_img),
                        ('CB4_RECT', CB4_RECT, cb4_rect_img),
                        ('CB4_DATA', CB4_DATA, cb4_data_img),
                        ('环形缓冲', RING, ring_img),
                        ('零区4K', ZERO, zero_img)):
        g = seg(va, len(img))
        extra = ''
        if nm == 'CB_DATA' and g != img:
            # 首字 = 运行时计数戳（7n+），其余应仍为 0x66
            st = struct.unpack_from('<I', g, 0)[0]
            extra = '  (首字=计数戳 0x%08x, 其余%s)' % (
                st, '一致' if g[4:] == img[4:] else '✗')
        if nm == 'CB2_DATA' and g != img:
            st = struct.unpack_from('<I', g, 0)[0]
            chcr = struct.unpack_from('<I', g, 4)[0]
            extra = '  (首字=计数戳 0x%08x, [1]=D2_CHCR 0x%08x, 其余%s)' % (
                st, chcr, '一致' if g[8:] == img[8:] else '✗')
        if nm == 'CB3_RECT' and g != img:
            st = struct.unpack_from('<I', g, 0)[0]
            extra = '  (word0=head3 大调用计数 = %d)' % st
        if nm == 'CB3_DATA' and g != img:
            extra = '  (运行时大调用槽，见 L 节解码)'
        if nm == 'CB4_DATA' and g != img:
            st = struct.unpack_from('<I', g, 0)[0]
            extra = '  (首字=计数戳 0x%08x, 其余%s)' % (
                st, '一致' if g[4:] == img[4:] else '✗')
        if nm == 'CB2_RECT' and g != img:
            # 7p 曾征用为 a0/a1 暂存槽；7u 起不再写，不一致=旧存档/历史残留
            extra = '  (7u 起不再作暂存槽；不一致=旧存档或残留)'
        print('  %-8s@0x%08x  %s%s' % (nm, va, '一致 OK' if g == img else '✗ 不一致', extra))

    # ---- D3: VRAM 探针判读 ----
    print('== D3 VRAM 探针判读 ==')
    import importlib.util as u
    spec2 = u.spec_from_file_location('sc', '99_公共/工具/35_文本区全盘扫描.py')
    sc = u.module_from_spec(spec2); spec2.loader.exec_module(sc)
    sc.BIN = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
    files = {n: (l, s) for n, l, s in sc.list_files()}
    lba, sz = files['STDATA/COMNCHAR.PAC']
    pac = sc.read_at(sc.BIN, lba, sz)
    sig = pac[0x2B000 + (7 * 16 + 8) * 128: 0x2B000 + (7 * 16 + 8) * 128 + 64]
    VB = None
    for cand in (0x28215B, 0x201DDB):
        v = blob[cand:cand + 0x100000]
        off = (0x20 + 7 * 16 + 8) * 2048
        if len(v) == 0x100000 and v[off:off + 64] == sig:
            VB = cand
            break
    if VB is None:
        print('  ⚠ 未能定位 VRAM 段')
        vraw = None
    else:
        print('  VRAM 基址 = blob+0x%X' % VB)
        vraw = blob[VB:VB + 0x100000]
    if vraw is not None:
        # 7p 双探针判读：谢格(hw44,y224)←0x66+戳 / 空洞格(hw96,y224)←0x77+戳
        #   都落地 → 时机问题解决，进生产版；
        #   空洞落、谢格不落 → 字库页重传者实锤（转去找重传者）；
        #   都不落 → DrawSync 窗口仍不够 → 再取证
        for name, xhw, fill in (('谢格', 44, 0x6666), ('空洞格', 96, 0x7777)):
            off2 = 224 * 2048 + xhw * 2
            cell = b''.join(vraw[off2 + r * 2048: off2 + r * 2048 + 8]
                            for r in range(16))
            hws = struct.unpack('<64H', cell)
            nfill = sum(1 for w in hws if w == fill)
            nz = sum(1 for w in hws if w != 0)
            print('  %s(hw%d,y224): 首半字=0x%04x  %04x半字=%d/64  非零=%d/64'
                  % (name, xhw, hws[0], fill, nfill, nz))
            if nfill >= 60:
                print('    ★ 落地实证！最后一次成功 PIO = 第 %d 次（0 基计数）' % hws[0])
            elif nz == 0:
                print('    全零（v7 动态格留白；原版字形非零时=被清过/未落地）')
            else:
                print('    = 原字形 → 该路径未落地')
        # 7s 真空洞探针 (384,0)：游戏永不写的区域——落地即持久，一锤定音
        if True:
            off2 = 0 * 2048 + 384 * 2
            cell = b''.join(vraw[off2 + r * 2048: off2 + r * 2048 + 8]
                            for r in range(16))
            hws = struct.unpack('<64H', cell)
            n88 = sum(1 for w in hws if w == 0x8888)
            print('  真空洞(hw384,y0): 首半字=0x%04x  8888半字=%d/64'
                  % (hws[0], n88))
            if n88 >= 60:
                print('    ★★ PIO 落地实证且持久！("零痕迹"系字库页重传覆盖)')
            elif n88 > 0:
                print('    ★ 残迹（部分落地）')
            else:
                print('    零痕迹 → PIO 命令从未写 VRAM（疑 GP1(01h) flush 吞弃）')

    print('== E 126KB洞其余部分 0x%08x~0x800C0000 ==' % (ZERO + 4096))
    print('   [注] 7v 起 CB5 字库页命中槽位于 0x800A3000，本区非零属预期（见 M 节）。')
    s = seg(ZERO + 4096, 0x800C0000 - (ZERO + 4096))
    nz = sum(1 for b in s if b)
    print('  非零字节=%d / %d' % (nz, len(s)))

    print('== J 钩子仪表区 (0x%08x) ==' % MB)
    mb = struct.unpack_from('<8I', ram, MB - 0x80000000)
    names = ['counter(弃用)', 'p1数(y480)', 'p2数(y488)',
             'cb数(谢格劫持)', 'ring_head', 'GPUSTAT@劫持',
             'cb2数(p2纯计数+18)', '进度*(D9F9C)@劫持']
    for nm, v in zip(names, mb):
        print('  %-18s = %08x' % (nm, v))
    gs = mb[5]
    print('  [遥测] GPUSTAT bit10(可收块传输,LoadImage轮询位) = %d   bit26/27=%d/%d'
          % ((gs >> 10) & 1, (gs >> 26) & 1, (gs >> 27) & 1))
    poll = mb[7]
    if poll > 0xFFFF:
        print('  [遥测] bit10 轮询: （槽位值 0x%08x 非 7r 语义/旧版存档）' % poll)
    elif poll == 0:
        print('  [遥测] bit10 轮询: 超时未中（0xFFFF 次内没等到）')
    else:
        print('  [遥测] bit10 轮询: 命中！剩余=0x%x → 第 %d 次检查命中'
              % (poll, 0xFFFF - poll + 1))
    # CB2_DATA[1] = D2_CHCR@劫持（7r 遥测）
    cb2d = seg(CB2_DATA, 8)
    chcr = struct.unpack_from('<I', cb2d, 4)[0]
    print('  [遥测] D2_CHCR@劫持 = %08x  (bit24=ch2忙: %d)'
          % (chcr, (chcr >> 24) & 1))

    # ---- K: 监听环形缓冲解码 ----
    print('== K LoadImage 监听环形缓冲 ==')
    head = mb[4]
    entries = []
    for i in range(128):
        e = struct.unpack_from('<4I', ram, RING - 0x80000000 + i * 16)
        if 0x80000000 <= e[0] <= 0x80FFFFFF:      # 合法 ra 才算真记录
            entries.append((i, e))
    print('  非空槽位 %d/128  head=%d' % (len(entries), head))
    if not entries:
        print('  （LoadImage 从未被调用！）')
    else:
        order = [i for i, _ in entries]
        seq = [i for i in order if i >= head] + [i for i in order if i < head]
        print('  idx   caller     rect.x  rect.y  rect.w  rect.h  a1数据指针')
        for i in seq[-48:]:
            ra, xy, wh, a1v = struct.unpack_from('<4I', ram, RING - 0x80000000 + i * 16)
            x, y = xy & 0xFFFF, (xy >> 16) & 0xFFFF
            ww, hh = wh & 0xFFFF, (wh >> 16) & 0xFFFF
            mark = ''
            if (x, y, ww, hh) == (44, 224, 4, 16):
                mark = ' ←rect劫持'
            elif (x, y) == (0, 480) and (ww, hh) == (256, 8) and \
                    a1v == poc.CB_DATA_VA:
                mark = ' ←数据劫持'
            print('  %3d   0x%08x  %6d  %6d  %6d  %6d  0x%08x%s'
                  % (i, ra, x, y, ww, hh, a1v, mark))
        if len(seq) > 48:
            print('  ...（仅显示最近 48 条，共 %d 条）' % len(seq))

    # ---- L: 7u 特殊上传记录槽（已滤 y480/y488 调色板条带 + a1=0x80068000 动画）----
    print('== L 特殊上传记录槽 (7v: 启动首批64条 / 7u: 最后64条；已滤条带+动画) ==')
    try:
        head3 = struct.unpack_from('<I', ram, CB3_RECT - 0x80000000)[0]
        print('  head3 = %d  (★7u 语义 = 非条带、非动画的 LoadImage 调用总数)' % head3)
        if head3 == 0:
            print('  （零命中：整个流程只有调色板条带和动画上传 → 字库不走 LoadImage，'
                  '需转静态路线 / 查游戏自己的 DMA 通道）')
        else:
            n = 0
            for s in range(64):
                w = struct.unpack_from('<4I', ram,
                                       CB3_DATA - 0x80000000 + s * 16)
                ra_ptr, xyv, whv, a1v = w
                x, y = xyv & 0xFFFF, (xyv >> 16) & 0xFFFF
                ww, hh = whv & 0xFFFF, (whv >> 16) & 0xFFFF
                if whv == 0 and xyv == 0:
                    continue
                n += 1
                print('  槽%02d: rect@0x%08x  (x=%d,y=%d,w=%d,h=%d)  数据源=0x%08x'
                      % (s, ra_ptr, x, y, ww, hh, a1v))
            if n:
                print('  ★ 判读：7v 槽序=启动期调用序（不再被后期贴图流冲掉）；')
                print('    ① 找 rect 落字库页 (x0~128, y32~272) 的条目 = 字库上传者')
                print('    ② a1 稳定 RAM 缓冲 → 把中文字模填进去，游戏亲自上传（Plan C）')
                print('    ③ 若全是小 h 分块且 a1 递增 → 字库按行带分块上传，同样可寄生')
                print('    ④ 与 M 节 hit3 交叉验证：L 有字库条目而 M 为 0 = 该条 x≥256')
                print('    [注] CB3 尾与零区重叠，槽48~63 可能被游戏队列数据污染，以 M 节为准')
    except Exception as e:
        print('  （CB3 槽解码失败: %s）' % e)

    # ---- M: 7v 字库页命中槽（rect.x < 256）----
    print('== M 字库页命中槽 (7v: rect.x<256，已滤条带+动画) ==')
    c5r, c5d = poc.CB5_RECT_VA, poc.CB5_DATA_VA
    hit3, spare = struct.unpack_from('<2I', ram, c5r - 0x80000000)
    c5seg = seg(c5d, 32 * 16)
    nz5 = sum(1 for b in c5seg if b)
    print('  hit3 = %d  备用 = 0x%08x  槽区非零字节 = %d'
          % (hit3, spare, nz5))
    if nz5 == 0:
        print('  （无数据：该存档来自 7u 或更早版本；或 x<256 的上传从未发生）')
    else:
        for s in range(32):
            rp, xyv, whv, a1v = struct.unpack_from(
                '<4I', ram, c5d - 0x80000000 + s * 16)
            if xyv == 0 and whv == 0:
                continue
            x, y = xyv & 0xFFFF, (xyv >> 16) & 0xFFFF
            ww, hh = whv & 0xFFFF, (whv >> 16) & 0xFFFF
            tag = ' ←字库页!' if (32 <= y < 272 and x < 128) else ''
            print('  槽%02d: rect@0x%08x  (x=%d,y=%d,w=%d,h=%d)  '
                  '数据源=0x%08x%s' % (s, rp, x, y, ww, hh, a1v, tag))
        print('  ★ 判读：hit3>0 且有「字库页」标记 → 字库走 LoadImage，')
        print('    a1 稳定 RAM 缓冲即可寄生上传（Plan C 成立）；')
        print('    hit3=0 → 字库不经 LoadImage → 转静态扩容（改光盘字库 + UV/tpage 补丁）。')


if __name__ == '__main__':
    main()
