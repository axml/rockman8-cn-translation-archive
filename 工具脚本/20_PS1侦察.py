# -*- coding: utf-8 -*-
"""
20_PS1侦察.py  ——  PlayStation 1 镜像侦察工具（只读，不改动任何文件）

拿到一张 PS1 光盘先跑这个，回答三个决定项目难度的问题：

  1. 文本在哪个文件里？      -> 按文件统计 SJIS 日文密度 + 最长连续串
  2. 文本压没压缩？          -> 字节熵 + 压缩特征（熵 >7.5 基本就是压缩/加密）
  3. 字库是不是 TIM 纹理？   -> 全盘扫 TIM 头，列出所有纹理的位深与尺寸

用法：
    python tools/20_PS1侦察.py                      # 扫 02_双界仪/00_原始ROM 下所有光盘
    python tools/20_PS1侦察.py --disc 1             # 只扫第 1 张
    python tools/20_PS1侦察.py --extract            # 额外把"疑似文本"文件导出到 02_双界仪/06_PS1侦察/提取/
    python tools/20_PS1侦察.py --list               # 只列文件树，不做内容扫描

输出：
    02_双界仪/06_PS1侦察/文件清单_DiscN.csv   每个文件一行（LBA/大小/熵/日文密度/最长串/AI判定）
    02_双界仪/06_PS1侦察/PS1侦察报告.md       汇总结论 + 建议路线
"""
import os
import re
import sys
import csv
import math
import struct
import argparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROMDIR = os.path.join(ROOT, '02_双界仪/00_原始ROM')
OUTDIR = os.path.join(ROOT, '02_双界仪/06_PS1侦察')
EXTRACTDIR = os.path.join(OUTDIR, '提取')

RAW_SECTOR = 2352          # MODE2/2352 物理扇区
USER_OFF = 24              # 同步(12)+头(4)+子头(8)
FORM1_SIZE = 2048          # 数据扇区有效载荷
FORM2_SIZE = 2324          # 视频扇区有效载荷
ISO_BLOCK = 2048


# ---------------------------------------------------------------- 镜像读取
class DiscImage:
    """一张 BIN/CUE 光盘。按 MODE2/2352 读取，并按子头自动区分 Form1/Form2。

    用 mmap 映射整个镜像，避免逐扇区 seek，几万次调用能从分钟级降到秒级。
    """

    def __init__(self, cue_path):
        import mmap
        self.cue_path = cue_path
        self.bin_path = self._parse_cue(cue_path)
        self.size = os.path.getsize(self.bin_path)
        self.sectors = self.size // RAW_SECTOR
        self._f = open(self.bin_path, 'rb')
        self._mm = mmap.mmap(self._f.fileno(), 0, access=mmap.ACCESS_READ)

    @staticmethod
    def _parse_cue(cue_path):
        d = os.path.dirname(cue_path)
        with open(cue_path, 'r', encoding='utf-8', errors='replace') as fp:
            for line in fp:
                m = re.match(r'\s*FILE\s+"(.+?)"\s+BINARY', line, re.I)
                if m:
                    return os.path.join(d, m.group(1))
        raise RuntimeError('cue 里没找到 FILE 行: %s' % cue_path)

    def close(self):
        try:
            self._mm.close()
        except Exception:
            pass
        try:
            self._f.close()
        except Exception:
            pass

    def user_data(self, lba):
        """一个扇区的用户数据（按 Form1/Form2 自适应）。"""
        base = lba * RAW_SECTOR
        if base + USER_OFF + 4 > self.size:
            return b''
        submode = self._mm[base + 18]          # 子头第 3 字节
        if submode & 0x20:                     # bit5 = Form2
            return self._mm[base + USER_OFF:base + USER_OFF + FORM2_SIZE]
        return self._mm[base + USER_OFF:base + USER_OFF + FORM1_SIZE]

    def iso_block(self, n):
        """ISO9660 逻辑块（2048）。"""
        d = self.user_data(n)
        return d[:ISO_BLOCK] if len(d) >= ISO_BLOCK else d

    def read_extent(self, lba, size, cap=None):
        """读一段文件数据：按扇区剥头拼接，最后按声明大小截断。

        cap 不为空时只读前 cap 字节（用于大文件抽样，省时间）。
        """
        want = size if cap is None else min(size, cap)
        out = bytearray()
        n = 0
        while len(out) < want and lba + n < self.sectors:
            out += self.user_data(lba + n)
            n += 1
        return bytes(out[:want])


# ---------------------------------------------------------------- ISO9660
class IsoEntry:
    __slots__ = ('name', 'lba', 'size', 'is_dir', 'path')

    def __init__(self, name, lba, size, is_dir, path):
        self.name = name
        self.lba = lba
        self.size = size
        self.is_dir = is_dir
        self.path = path


def iso_parse(blk):
    """解析一个目录记录块，返回 [IsoEntry]（不含 . 和 ..）。"""
    out = []
    i = 0
    while i < len(blk):
        rec_len = blk[i]
        if rec_len == 0:
            # 本扇区记录结束，跳到下一个 2048 边界
            i = (i // ISO_BLOCK + 1) * ISO_BLOCK
            continue
        if i + rec_len > len(blk):
            break
        ext_attr = blk[i + 1]
        lba = struct.unpack('<I', blk[i + 2:i + 6])[0]
        size = struct.unpack('<I', blk[i + 10:i + 14])[0]
        flags = blk[i + 25]
        name_len = blk[i + 32]
        raw_name = blk[i + 33:i + 33 + name_len]
        i += rec_len
        if name_len == 1 and raw_name[0] in (0, 1):
            continue                                    # . / ..
        name = raw_name.decode('ascii', 'replace')
        name = re.sub(r';\d+$', '', name)               # 去掉 ;1 版本号
        out.append(IsoEntry(name, lba, size, bool(flags & 0x02), ''))
    return out


def iso_walk(img, lba, size, path, acc, depth=0):
    """递归遍历目录树。"""
    if depth > 8:
        return
    data = img.read_extent(lba, size)
    for e in iso_parse(data):
        full = (path + '/' + e.name) if path else e.name
        e.path = full
        if e.is_dir:
            acc.append(e)
            iso_walk(img, e.lba, e.size, full, acc, depth + 1)
        else:
            acc.append(e)
    return acc


# ---------------------------------------------------------------- 内容探测
def shannon_entropy(data):
    if not data:
        return 0.0
    cnt = [0] * 256
    for b in data:
        cnt[b] += 1
    n = len(data)
    h = 0.0
    for c in cnt:
        if c:
            p = c / n
            h -= p * math.log2(p)
    return h


def sjis_text_scan(data, max_scan=None):
    """统计 SJIS 日文文本。

    返回 dict: kana_kanji(解码出的日文字符数), max_run(最长连续串字符数),
               runs(前若干条长串的位置), ascii_run
    cp932 比 shift_jis 多认 NEC 扩展符号（①②③/Ⅰ-Ⅹ），用它做探测更全。
    """
    if max_scan:
        data = data[:max_scan]
    n = len(data)
    i = 0
    total = 0
    max_run = 0
    runs = []
    cur = 0
    cur_start = 0
    while i < n:
        b = data[i]
        ch = None
        step = 1
        if (0x81 <= b <= 0x9F) or (0xE0 <= b <= 0xFC):
            if i + 1 < n:
                t = data[i + 1]
                if (0x40 <= t <= 0x7E) or (0x80 <= t <= 0xFC):
                    try:
                        ch = bytes(data[i:i + 2]).decode('cp932')
                        step = 2
                    except Exception:
                        ch = None
        if ch and _is_jp(ch):
            cur += 1
            total += 1
            if cur == 1:
                cur_start = i
            if cur > max_run:
                max_run = cur
        else:
            if cur >= 6:
                runs.append((cur_start, cur))
            cur = 0
            # 跳到下一个可能的字符起点
            if step == 2 and ch is None:
                i += 1
                continue
        i += step
    if cur >= 6:
        runs.append((cur_start, cur))
    runs.sort(key=lambda x: -x[1])
    return {'kana_kanji': total, 'max_run': max_run, 'runs': runs[:12]}


def _is_jp(ch):
    o = ord(ch)
    return (0x3040 <= o <= 0x30FF) or (0x4E00 <= o <= 0x9FFF) or \
           (0x3000 <= o <= 0x303F) or (0xFF00 <= o <= 0xFF9F) or \
           (0x2460 <= o <= 0x24FF) or (0x2160 <= o <= 0x217F) or \
           (0x3230 <= o <= 0x32FF)


BPP_NAME = {0: '4bpp', 1: '8bpp', 2: '16bpp', 3: '24bpp', 4: 'mixed'}


def tim_scan(data, limit=200):
    """扫描 TIM 纹理头。

    TIM 结构：
      0x00 id(10 00) 0x02 version(00 00) 0x04 flags(4B)
      若有 CLUT(flags&0x08)：0x08 clut_size(4B) 0x0C x,y,w,h(各2B) 之后是调色板数据
      之后是图像块：id(10 00) version x,y,w,h 之后是像素数据
    返回 [(offset, bpp名, has_clut, w, h)]
    """
    out = []
    i = 0
    n = len(data)
    while i + 8 <= n:
        if not (data[i] == 0x10 and data[i + 1] == 0 and data[i + 2] == 0 and data[i + 3] == 0):
            i += 1
            continue
        flags = struct.unpack('<I', data[i + 4:i + 8])[0]
        mode = flags & 0x7
        if mode > 4:
            i += 4
            continue
        has_clut = bool(flags & 0x08)
        pos = i + 8
        if has_clut:
            if pos + 12 > n:
                i += 4
                continue
            clut_size = struct.unpack('<I', data[pos:pos + 4])[0]
            if clut_size < 12 or clut_size % 4:
                i += 4
                continue
            pos += clut_size                                  # 整个 CLUT 块（含 12 字节头）
        if pos + 8 > n:
            i += 4
            continue
        if not (data[pos] == 0x10 and data[pos + 1] == 0):
            i += 4
            continue
        w, h = struct.unpack('<HH', data[pos + 4:pos + 8])
        if 0 < w <= 1024 and 0 < h <= 1024:
            out.append((i, BPP_NAME[mode], has_clut, w, h))
            if len(out) >= limit:
                break
        i += 4
    return out


def is_likely_compressed(entropy, text_density, size):
    """粗判压缩：熵高且几乎无日文文本。"""
    if size < 4096:
        return False
    return entropy > 7.4 and text_density < 0.005


# ---------------------------------------------------------------- 主流程
def find_discs(only=None):
    res = []
    if not os.path.isdir(ROMDIR):
        return res
    for name in sorted(os.listdir(ROMDIR)):
        d = os.path.join(ROMDIR, name)
        if not os.path.isdir(d):
            continue
        m = re.search(r'Disc\s*(\d+)', name, re.I)
        idx = int(m.group(1)) if m else 0
        if only is not None and idx != only:
            continue
        for f in os.listdir(d):
            if f.lower().endswith('.cue'):
                res.append((idx, name, os.path.join(d, f)))
                break
    return res


def scan_disc(idx, name, cue_path, do_extract=False, list_only=False):
    print('=' * 64)
    print('光盘 %d：%s' % (idx, name))
    img = DiscImage(cue_path)
    print('  镜像 %s' % os.path.basename(img.bin_path))
    print('  大小 %.1f MB / %d 扇区 (MODE2/2352)' % (img.size / 1048576, img.sectors))

    # PVD
    pvd = img.iso_block(16)
    if pvd[0] != 1:
        print('  !! 扇区16 不是 PVD，标准 ISO9660 假设失败')
        return None
    vol_id = pvd[40:72].decode('ascii', 'replace').strip()
    print('  卷标识: %r  卷空间 %d 块' %
          (vol_id, struct.unpack('<I', pvd[80:84])[0]))
    root_lba = struct.unpack('<I', pvd[156 + 2:156 + 6])[0]
    root_size = struct.unpack('<I', pvd[156 + 10:156 + 14])[0]

    entries = iso_walk(img, root_lba, root_size, '', [])
    files = [e for e in entries if not e.is_dir]
    dirs = [e for e in entries if e.is_dir]
    print('  目录 %d 个 / 文件 %d 个' % (len(dirs), len(files)))

    rows = []
    for e in files:
        if list_only:
            rows.append(dict(路径=e.path, LBA=e.lba, 大小=e.size, 熵=0, 日文字数=0,
                             最长串=0, TIM数=0, 判定=''))
            continue
        ext = os.path.splitext(e.path)[1].upper()
        media = ext in ('.XA', '.STR', '.DA', '.MOV', '.VAG', '.MOV')
        # 音视频流只抽头部 64KB 看熵；其余文件全量读
        data = img.read_extent(e.lba, e.size, cap=65536 if media else None)
        ent = shannon_entropy(data[:4 * 1024 * 1024]) if data else 0.0
        ts = sjis_text_scan(data) if not media else {'kana_kanji': 0, 'max_run': 0, 'runs': []}
        dens = ts['kana_kanji'] / max(1, len(data))
        comp = is_likely_compressed(ent, dens, len(data))
        # TIM 扫描（只对非媒体、且小于 64MB 的文件做）
        tims = tim_scan(data) if (not media and 0 < len(data) <= 64 * 1024 * 1024) else []
        if media:
            verdict = '音视频流(XA/STR)'
        elif ts['max_run'] >= 12 and ts['kana_kanji'] >= 80:
            verdict = '疑似文本'
        elif comp:
            verdict = '疑似压缩'
        elif ent > 7.4:
            verdict = '高熵(压缩/加密?)'
        elif tims:
            verdict = '含TIM纹理'
        elif ts['kana_kanji'] >= 20:
            verdict = '含少量日文'
        else:
            verdict = '二进制/数据'
        rows.append(dict(路径=e.path, LBA=e.lba, 大小=e.size,
                         熵='%.3f' % ent, 日文字数=ts['kana_kanji'],
                         最长串=ts['max_run'], 判定=verdict,
                         TIM数=len(tims), _tims=tims,
                         _runs=ts['runs'], _data=data))
        if do_extract and verdict == '疑似文本':
            os.makedirs(EXTRACTDIR, exist_ok=True)
            safe = e.path.strip('/').replace('/', '_')
            with open(os.path.join(EXTRACTDIR, 'D%d_%s' % (idx, safe)), 'wb') as fo:
                fo.write(data)

    img.close()

    # 写 CSV
    os.makedirs(OUTDIR, exist_ok=True)
    csv_path = os.path.join(OUTDIR, '文件清单_Disc%d.csv' % idx)
    with open(csv_path, 'w', encoding='utf-8-sig', newline='') as fo:
        w = csv.writer(fo)
        w.writerow(['路径', '类型', 'LBA', '大小', '熵', '日文字数', '最长串', 'TIM数', '判定'])
        for e in dirs:
            w.writerow([e.path, 'DIR', e.lba, e.size, '', '', '', '', ''])
        for r in sorted(rows, key=lambda x: -x['日文字数']):
            w.writerow([r['路径'], 'FILE', r['LBA'], r['大小'], r['熵'],
                        r['日文字数'], r['最长串'], r.get('TIM数', ''),
                        r['判定']])
    print('  清单 -> %s' % os.path.relpath(csv_path, ROOT))

    return dict(idx=idx, name=name, vol=vol_id, rows=rows, dirs=dirs,
                files=len(files), img=os.path.basename(img.bin_path))


def make_report(results):
    os.makedirs(OUTDIR, exist_ok=True)
    p = os.path.join(OUTDIR, 'PS1侦察报告.md')
    L = []
    L.append('# PS1《双界仪》(Soukaigi) 侦察报告\n')
    L.append('> 只读侦察：以下结论全部来自对原始镜像的字节级分析，未修改任何文件。\n')

    L.append('## 一、镜像概况\n')
    L.append('| 碟 | 镜像文件 | 卷标识 | 目录数 | 文件数 |')
    L.append('|---|---|---|---|---|')
    for r in results:
        if not r:
            continue
        L.append('| Disc %d | %s | `%s` | %d | %d |' %
                 (r['idx'], r['img'], r['vol'], len(r['dirs']), r['files']))
    L.append('')

    # 全部文件按日文密度排名
    allrows = []
    for r in results:
        if not r:
            continue
        for row in r['rows']:
            row = dict(row)
            row['_disc'] = r['idx']
            allrows.append(row)
    allrows.sort(key=lambda x: -x['日文字数'])

    L.append('## 二、疑似文本文件排行（按解码出的日文字符数）\n')
    L.append('| 碟 | 文件 | 大小 | 熵 | 日文字数 | 最长连续串 | 判定 |')
    L.append('|---|---|---|---|---|---|---|')
    for row in allrows[:25]:
        L.append('| %d | `%s` | %s | %s | %d | %d | %s |' %
                 (row['_disc'], row['路径'], _hsize(row['大小']), row['熵'],
                  row['日文字数'], row['最长串'], row['判定']))
    L.append('')

    L.append('## 三、疑似压缩文件（熵 > 7.4 且无日文）\n')
    comp = [r for r in allrows if r['判定'] in ('疑似压缩', '高熵(压缩/加密?)')]
    comp.sort(key=lambda x: -x['大小'])
    if comp:
        L.append('| 碟 | 文件 | 大小 | 熵 | 判定 |')
        L.append('|---|---|---|---|---|')
        for row in comp[:20]:
            L.append('| %d | `%s` | %s | %s | %s |' %
                     (row['_disc'], row['路径'], _hsize(row['大小']), row['熵'], row['判定']))
    else:
        L.append('未发现高熵文件。')
    L.append('')

    L.append('## 四、TIM 纹理与字库候选\n')
    tim_rows = [r for r in allrows if r.get('TIM数')]
    tim_rows.sort(key=lambda x: -x['TIM数'])
    if tim_rows:
        L.append('| 碟 | 文件 | TIM 数 | 尺寸样本 |')
        L.append('|---|---|---|---|')
        for row in tim_rows[:15]:
            sample = '、'.join('%s %dx%d' % (t[1], t[3], t[4]) for t in row['_tims'][:4])
            L.append('| %d | `%s` | %d | %s |' %
                     (row['_disc'], row['路径'], row['TIM数'], sample))
        L.append('')
        # 字库候选：4bpp/8bpp 且宽高呈字形阵列比例
        L.append('**字库候选**（4bpp/8bpp 纹理，通常为一张排满字模的大图）：\n')
        cand = []
        for row in allrows:
            for t in row.get('_tims', []):
                if t[1] in ('4bpp', '8bpp') and t[3] >= 128 and t[4] >= 64:
                    cand.append((row['_disc'], row['路径'], t[0], t[1], t[3], t[4]))
        if cand:
            L.append('| 碟 | 文件 | TIM偏移 | 位深 | 宽 | 高 |')
            L.append('|---|---|---|---|---|---|')
            for c in cand[:25]:
                L.append('| %d | `%s` | 0x%X | %s | %d | %d |' % c)
        else:
            L.append('未发现符合条件的 4bpp/8bpp 大字模纹理。')
    else:
        L.append('未发现 TIM 纹理（文本可能直接在 EXE 里以代码页形式存在）。')
    L.append('')

    L.append('## 五、疑似文本文件的最长连续日文串（实锤片段）\n')
    shown = 0
    for row in allrows:
        if row['判定'] != '疑似文本':
            continue
        for off, ln in row.get('_runs', [])[:3]:
            print_off = off
            L.append('- Disc %d `%s` @0x%X 连续 %d 字' %
                     (row['_disc'], row['路径'], print_off, ln))
            shown += 1
        if shown > 20:
            break
    if not shown:
        L.append('（无 —— 说明文本不是明文 SJIS，很可能被压缩或用了自定义编码）')
    L.append('')

    with open(p, 'w', encoding='utf-8') as fo:
        fo.write('\n'.join(L))
    return p


def _hsize(n):
    for u, s in (('GB', 1 << 30), ('MB', 1 << 20), ('KB', 1 << 10)):
        if n >= s:
            return '%.1f%s' % (n / s, u)
    return '%dB' % n


def main():
    ap = argparse.ArgumentParser(description='PS1 镜像侦察（只读）')
    ap.add_argument('--disc', type=int, default=None, help='只扫第 N 张碟')
    ap.add_argument('--extract', action='store_true', help='导出疑似文本文件')
    ap.add_argument('--list', action='store_true', help='只列文件树，不扫内容')
    args = ap.parse_args()

    discs = find_discs(args.disc)
    if not discs:
        print('!! 在 %s 下没找到任何带 .cue 的光盘文件夹' % ROMDIR)
        return 1

    results = []
    for idx, name, cue in discs:
        try:
            results.append(scan_disc(idx, name, cue, args.extract, args.list))
        except Exception as ex:
            print('  !! 扫描 Disc %d 出错: %s' % (idx, ex))
            results.append(None)

    if not args.list:
        p = make_report(results)
        print()
        print('报告 -> %s' % os.path.relpath(p, ROOT))
    return 0


if __name__ == '__main__':
    sys.exit(main())
