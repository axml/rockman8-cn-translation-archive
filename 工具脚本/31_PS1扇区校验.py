#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
31_PS1扇区校验.py —— Mode2 Form1 扇区的 EDC/ECC 重算工具

用途：改写 PS1 镜像扇区的用户数据后，必须重算 EDC(4B @2072) 与 ECC P/Q(172+104B @2076/2248)，
否则严格模拟器/实机会报读盘错误。

自测：对原盘任意扇区重算 EDC/ECC，结果必须与原字节完全一致（--selftest）。
"""
import sys, os

SEC = 2352
EDC_POS = 0x818   # 2072
ECC_POS = 0x81C   # 2076

# ---- 查表初始化 ----
_edc_lut = [0] * 256
_ecc_f_lut = [0] * 256
_ecc_b_lut = [0] * 256


def _init():
    for i in range(256):
        edc = i
        for _ in range(8):
            edc = (edc >> 1) ^ (0xD8018001 if edc & 1 else 0)
        _edc_lut[i] = edc & 0xFFFFFFFF
        j = (i << 1) ^ (0x11D if i & 0x80 else 0)
        j &= 0xFF
        _ecc_f_lut[i] = j
    for i in range(256):
        _ecc_b_lut[i ^ _ecc_f_lut[i]] = i


_init()


def edc_compute(data, edc=0):
    for b in data:
        edc = (edc >> 8) ^ _edc_lut[(edc ^ b) & 0xFF]
    return edc & 0xFFFFFFFF


def _ecc_block(src, major_count, minor_count, major_mult, minor_inc, dest, dest_off):
    size = major_count * minor_count
    for major in range(major_count):
        index = (major >> 1) * major_mult + (major & 1)
        ecc_a = 0
        ecc_b = 0
        for _ in range(minor_count):
            temp = src[index]
            index += minor_inc
            if index >= size:
                index -= size
            ecc_a ^= temp
            ecc_b ^= temp
            ecc_a = _ecc_f_lut[ecc_a]
        ecc_a = _ecc_b_lut[_ecc_f_lut[ecc_a] ^ ecc_b]
        dest[dest_off + major] = ecc_a
        dest[dest_off + major + major_count] = ecc_a ^ ecc_b


def ecc_generate(sector):
    """sector: bytearray(2352)，按 Mode2 Form1 规则重算 ECC（计算时地址字节清零）"""
    saved = bytes(sector[12:16])
    sector[12:16] = b'\x00\x00\x00\x00'
    # P 校验：86 列 × 24，步进 2/86
    _ecc_block(sector[12:], 86, 24, 2, 86, sector, ECC_POS)
    # Q 校验：52 列 × 43，步进 86/88
    _ecc_block(sector[12:], 52, 43, 86, 88, sector, ECC_POS + 0xAC)
    sector[12:16] = saved


def fix_sector(sector):
    """重算 EDC + ECC（原地修改 bytearray）"""
    assert sector[15] == 2, f'不是 Mode2 扇区 (mode={sector[15]})'
    edc = edc_compute(sector[16:2072])
    sector[EDC_POS:EDC_POS + 4] = edc.to_bytes(4, 'little')
    ecc_generate(sector)


def selftest(bin_path, n=50):
    """对原盘扇区重算，验证与原字节一致"""
    size = os.path.getsize(bin_path)
    nsec = size // SEC
    f = open(bin_path, 'rb')
    ok = bad = skip = 0
    # 沿镜像均匀抽样，跳过纯音频/空扇区
    step = max(1, nsec // n)
    for i in range(0, nsec, step):
        f.seek(i * SEC)
        s = bytearray(f.read(SEC))
        if s[:12] != bytes.fromhex('00ffffffffffffffffffff00'):
            skip += 1
            continue
        if s[15] != 2:
            skip += 1
            continue
        if s[18] & 0x20:   # form2（XA 音频等）：无 ECC，EDC 规则不同，不处理
            skip += 1
            continue
        orig = bytes(s)
        fix_sector(s)
        if bytes(s) == orig:
            ok += 1
        else:
            bad += 1
            diff = [k for k in range(SEC) if s[k] != orig[k]]
            print(f'  ✗ 扇区 {i}: {len(diff)} 字节不同, 首个差异 @{diff[0]:#x} '
                  f'原={orig[diff[0]]:#04x} 算={s[diff[0]]:#04x}')
    f.close()
    print(f'自测结果: 一致 {ok} / 不一致 {bad} / 跳过 {skip}')
    return bad == 0


if __name__ == '__main__':
    path = sys.argv[1] if len(sys.argv) > 1 else \
        '03_洛克人8/原版/Rockman 8 - Metal Heroes (Japan) (Track 1).bin'
    print(f'EDC/ECC 自测: {path}')
    ok = selftest(path, 60)
    sys.exit(0 if ok else 1)
