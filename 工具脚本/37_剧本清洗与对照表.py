# -*- coding: utf-8 -*-
"""37_剧本清洗与对照表.py —— 从原始解码结果清洗出干净日文剧本，并生成翻译工作台 CSV。

清洗规则（依据实际数据）：
  1. 纯「あ」段 = 填充/占位（0x00 既是假名あ，也被用作空白占位）→ 丢弃
  2. 含大量控制码（<ffXX> 占比>30%）→ 丢弃
  3. 段内重复模式（如 あほあ/YあYあ）→ 丢弃（字库排列表特征）
  4. 保留：真句（假名+汉字+标点）

产物：
  03_洛克人8/文本提取/剧本/clean/<名字>.txt   干净日文剧本
  03_洛克人8/翻译工作台.csv                   偏移,日文,中文字数预算,译文(待填)
"""
import os, csv, re, importlib.util as u
from collections import Counter

HERE = '03_洛克人8/_dbg/mm8'
_s = u.spec_from_file_location('fl', os.path.join(HERE, 'fontlib.py'))
fl = u.module_from_spec(_s); _s.loader.exec_module(fl)
_s2 = u.spec_from_file_location('do', os.path.join(HERE, 'decode_orig.py'))
do = u.module_from_spec(_s2); _s2.loader.exec_module(do)
_s3 = u.spec_from_file_location('sc', '99_公共/工具/35_文本区全盘扫描.py')
sc = u.module_from_spec(_s3); _s3.loader.exec_module(sc)

T = do.load_table()
SRCDIR = os.path.join('03_洛克人8', '文本提取', '剧本')
CLEANDIR = os.path.join(SRCDIR, 'clean')

# 明确排除的非文本区
EXCLUDE = ('BOSSAST',)


def rep3(s):
    if len(s) < 6:
        return 0.0
    g = Counter(s[i:i + 3] for i in range(len(s) - 2))
    return g.most_common(1)[0][1] / (len(s) - 2)


def clean_seg(t):
    # 去控制码统计
    ctrl = len(re.findall(r'<[0-9a-fA-F]{2,4}>|〔[0-9A-F?]{2,4}〕', t))
    body = re.sub(r'<[0-9a-fA-F]{2,4}>|〔[0-9A-F?]{2,4}〕', '', t)
    body = body.replace('·', '')
    if not body:
        return None
    if ctrl and ctrl / max(1, len(body)) > 0.30:
        return None
    # 纯あ 填充
    if set(body) <= set('あ'):
        return None
    # 重复模式（排列表）
    if len(body) >= 6 and rep3(body) > 0.34:
        return None
    # 至少 2 个"有信息"字符（非あ）
    if sum(1 for ch in body if ch != 'あ') < 2:
        return None
    return body


def main():
    os.makedirs(CLEANDIR, exist_ok=True)
    rows = []
    for fn in sorted(os.listdir(SRCDIR)):
        if not fn.endswith('.txt') or fn.startswith('_'):
            continue
        if any(x in fn for x in EXCLUDE):
            continue
        src = os.path.join(SRCDIR, fn)
        out_lines = []
        with open(src, encoding='utf-8') as f:
            head = f.readline().strip()
            for ln in f:
                if not ln.startswith('@'):
                    continue
                off_s, txt = ln[1:6], ln[7:].rstrip('\n')
                c = clean_seg(txt)
                if not c:
                    continue
                out_lines.append((off_s, c))
        dst = os.path.join(CLEANDIR, fn)
        with open(dst, 'w', encoding='utf-8') as w:
            w.write(head + '  [已清洗]\n')
            for off_s, c in out_lines:
                w.write('@%s  %s\n' % (off_s, c))
        rows.append((fn, len(out_lines), sum(len(c) for _, c in out_lines)))
        print('%-24s segs=%-4d chars=%-5d' % (fn, len(out_lines), sum(len(c) for _, c in out_lines)))

    print('\n合计 %d 段 / %d 字符' % (sum(r[1] for r in rows), sum(r[2] for r in rows)))


if __name__ == '__main__':
    main()
