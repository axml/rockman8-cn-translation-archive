# -*- coding: utf-8 -*-
"""36_全剧本导出.py —— 按 全盘文本区清单.txt 批量解码所有文本区，输出日文剧本。

产物：03_洛克人8/文本提取/剧本/<名字>@<偏移>.txt
      03_洛克人8/文本提取/剧本/_总览.txt

用法: python 36_全剧本导出.py
"""
import os, sys, importlib.util as u

HERE = '03_洛克人8/_dbg/mm8'
_s = u.spec_from_file_location('fl', os.path.join(HERE, 'fontlib.py'))
fl = u.module_from_spec(_s); _s.loader.exec_module(fl)
_s2 = u.spec_from_file_location('do', os.path.join(HERE, 'decode_orig.py'))
do = u.module_from_spec(_s2); _s2.loader.exec_module(do)
_s3 = u.spec_from_file_location('sc', '99_公共/工具/35_文本区全盘扫描.py')
sc = u.module_from_spec(_s3); _s3.loader.exec_module(sc)

T = do.load_table()
LIST = os.path.join('03_洛克人8', '文本提取', '全盘文本区清单.txt')
OUTDIR = os.path.join('03_洛克人8', '文本提取', '剧本')


def clean(t):
    """去掉控制码噪音，保留可读文本"""
    out = t
    for tag in ('<fe>', '<7e>'):
        out = out.replace(tag, '')
    return out.strip()


def main():
    os.makedirs(OUTDIR, exist_ok=True)
    files = {n: (lba, sz) for n, lba, sz in sc.list_files()}
    rows = []
    with open(LIST, encoding='utf-8') as f:
        lines = [ln for ln in f if not ln.startswith('#') and ln.strip()]
    for ln in lines:
        name, off_s, ln_s, cov_s, sz_s = ln.rstrip('\n').split('\t')
        off = int(off_s, 0)
        if name not in files:
            print('miss', name); continue
        lba, sz = files[name]
        buf = sc.read_at(sc.BIN, lba, sz)
        end = min(off + int(ln_s), len(buf))
        segs = do.decode(buf, off, end, T)
        good = []
        for o, t in segs:
            c = clean(t)
            plain = ''.join(ch for ch in c if ch not in '<>')
            # 保留有意义的段
            if len(plain) >= 2 and c.count('<') <= len(c) * 0.3:
                good.append((o, c))
        base = os.path.basename(name).replace('.PAC', '')
        path = os.path.join(OUTDIR, '%s@%s.txt' % (base, '%05x' % off))
        with open(path, 'w', encoding='utf-8') as w:
            w.write('# %s  @%#x  (%d 段)\n' % (name, off, len(good)))
            for o, c in good:
                w.write('@%05x  %s\n' % (o, c))
        chars = sum(len(c) for _, c in good)
        rows.append((name, off, len(good), chars, path))
        print('%-24s @%-8s segs=%-4d chars=%-5d -> %s' % (name, hex(off), len(good), chars, os.path.basename(path)))

    with open(os.path.join(OUTDIR, '_总览.txt'), 'w', encoding='utf-8') as w:
        w.write('# 全剧本总览\n# 文件\t区偏移\t段数\t字符数\n')
        for name, off, n, ch, p in rows:
            w.write('%s\t%#x\t%d\t%d\t%s\n' % (name, off, n, ch, os.path.basename(p)))
        w.write('\n合计: %d 段, %d 字符\n' % (sum(r[2] for r in rows), sum(r[3] for r in rows)))
    print('\n合计 %d 段 / %d 字符' % (sum(r[2] for r in rows), sum(r[3] for r in rows)))


if __name__ == '__main__':
    main()
