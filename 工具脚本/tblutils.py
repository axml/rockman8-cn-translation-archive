# -*- coding: utf-8 -*-
"""
tblutils.py —— 编码表(.tbl)读写与解码的公共模块

.tbl 是汉化圈通用的编码表格式，每行长这样：
    41=A            <- 字节 0x41 代表字符 A
    8140=あ         <- 字节 81 40 两个字节代表字符 あ
    0A=\n           <- 支持 \n \t \0 三种转义

以 ; 或 # 开头的行是注释，会被忽略。
不要手动改这个文件，它只是给其它脚本调用的工具箱。
"""

import os


def load_tbl(path):
    """读取 .tbl，返回 (单字节表, 双字节表)。"""
    b1, b2 = {}, {}
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        for line in f:
            line = line.strip()
            if not line or line[0] in ';#':
                continue
            if '=' not in line:
                continue
            k, v = line.split('=', 1)
            k = k.strip()
            if not k:
                continue
            try:
                raw = bytes.fromhex(k)
            except ValueError:
                continue
            v = (v.replace('\\n', '\n')
                  .replace('\\t', '\t')
                  .replace('\\0', '\x00'))
            if len(raw) == 1:
                b1[raw[0]] = v
            elif len(raw) == 2:
                b2[(raw[0], raw[1])] = v
    return b1, b2


def decode_at(data, pos, b1, b2):
    """从 pos 处尽力解出一个字符。

    返回 (字符, 消耗字节数)；解不出来返回 (None, 0)。
    优先匹配双字节，再退到单字节 —— 这与 Shift-JIS/GBK 的
    首位字节设计是兼容的，不会误判。
    """
    if pos + 1 < len(data):
        ch = b2.get((data[pos], data[pos + 1]))
        if ch is not None:
            return ch, 2
    ch = b1.get(data[pos])
    if ch is not None:
        return ch, 1
    return None, 0


def decode_all(data, b1, b2, start=0, end=None):
    """连续解码一段数据，遇到解不出的字节就停止。"""
    if end is None:
        end = len(data)
    out = []
    pos = start
    while pos < end:
        ch, n = decode_at(data, pos, b1, b2)
        if n == 0:
            break
        out.append(ch)
        pos += n
    return ''.join(out), pos - start


def encode_char(ch, b1, b2):
    """把单个字符编码成字节串；编不出来返回 None。"""
    for (hi, lo), c in b2.items():
        if c == ch:
            return bytes([hi, lo])
    for b, c in b1.items():
        if c == ch:
            return bytes([b])
    return None


def open_out(path):
    """打开一个待写入的 CSV。

    如果目标文件正被 Excel 之类占着，就自动换个带时间戳的名字，
    免得辛苦跑出来的结果因为一个锁就白费。
    返回 (文件对象, 实际使用的路径)。
    """
    import time
    try:
        return open(path, 'w', encoding='utf-8-sig', newline=''), path
    except PermissionError:
        root, ext = os.path.splitext(path)
        alt = '%s_%s%s' % (root, time.strftime('%H%M%S'), ext)
        print('  ⚠️  「%s」被占用（多半是 Excel 开着），改写到「%s」'
              % (os.path.basename(path), os.path.basename(alt)))
        return open(alt, 'w', encoding='utf-8-sig', newline=''), alt


# ---------------------------------------------------------------------------
# 字符归一：译文里用的写法 -> 游戏字符表里实际存在的写法
# （全角波浪号在游戏字符表里是 U+301C，不是 U+FF5E）
CHAR_NORMALIZE = {
    '\uff5e': '\u301c',
    '\u2019': "'",
    '\u2018': "'",
}


def norm_char(ch):
    return CHAR_NORMALIZE.get(ch, ch)
