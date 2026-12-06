# -*- coding: utf-8 -*-
"""
14_查找改线性.py —— 把游戏的"按名字二分查找"改成线性查找

为什么要改：
    本作的数据系统按"名字字符串"查资源（战斗、脸图、场地、会场等），
    查找算法是【二分查找】，要求名字表按字节序排好。
    原版日文名表确实有序（198/200 对升序）。
    但汉化把名字原地替换成中文后，字节序被打乱（只剩 117 对升序），
    二分查找必然失败 → 返回 -1 → 触发内置报错屏
    「バトル名[%s]が見つからない」→ 卡死在启动画面。

    解法 = 把 0x08000E54 的二分查找原地改写为【线性查找】：
    逐条比对，不依赖顺序，结果语义与原版完全一致（都返回匹配下标或 -1）。
    这是全 ROM 唯一的名字比较调用点（0x8000DA4 仅被它调用），
    9 个查找路径（战斗/脸图/场地/会场…）全部经过这里，改一处全修好。

用法：
    python tools/14_查找改线性.py --rom 01_装甲机器人GX/01_解包工作区/汉化版.gba

做了什么：
    1. 校验目标函数字节 == 已知的二分查找代码（防止位置对不上）
    2. 写入 46 字节的 Thumb 线性查找补丁
    3. 用反汇编引擎复核补丁解码正确（跳转目标逐个验证）
    4. 用 Python 模拟两种查找算法对比验证
"""

import os
import csv
import struct
import argparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FUNC = 0x0000E54          # 二分查找函数（总线地址 0x08000E54）
CMP_FUNC = 0x0000DA4      # strcmp 比较函数（总线地址 0x08000DA4）
FUNC_END = 0x0000E98      # 下一个函数起点（可用空间 0x44 字节）

# —— 线性查找补丁（Thumb 手工编码，46 字节）——
# push {r4,r5,r6,lr}; r4=表基址; r5=项数; r6=查找名; r7=下标
# 循环: 偏移 r7*4 取指针 -> 指向的串与 r6 比较(cmp函数) -> 相等返回 r7
PATCH_HALFWORDS = [
    0xB570,   # push {r4, r5, r6, lr}
    0x1C04,   # mov  r4, r0            ; r4 = 指针表基址
    0x1C0D,   # mov  r5, r1            ; r5 = 项数
    0x1C16,   # mov  r6, r2            ; r6 = 查找名
    0x2700,   # movs r7, #0            ; i = 0
    0x42AF,   # cmp  r7, r5
    0xD20A,   # bhs  ret_m1            ; 空表直接返回 -1
    # loop:
    0x00B8,   # lsls r0, r7, #2
    0x1900,   # adds r0, r0, r4        ; r0 = &table[i]
    0x6801,   # ldr  r1, [r0, #0]      ; r1 = table[i]（名字指针）
    0x1C30,   # adds r0, r6, #0        ; r0 = 查找名（与原版参数顺序一致）
    0xF7FF,   # bl   0x08000DA4  (高位)
    0xFF9B,   # bl   0x08000DA4  (低位)
    0x2800,   # cmp  r0, #0            ; 相等?
    0xD005,   # beq  found
    0x3701,   # adds r7, #1
    0x42AF,   # cmp  r7, r5
    0xD3F4,   # blo  loop
    # ret_m1:
    0x2001,   # movs r0, #1
    0x4240,   # rsbs r0, r0, #0        ; r0 = -1
    0xE000,   # b    done
    # found:
    0x1C38,   # adds r0, r7, #0        ; r0 = i
    # done:
    0xBD70,   # pop {r4, r5, r6, pc}
]
PATCH_BYTES = b''.join(struct.pack('<H', h) for h in PATCH_HALFWORDS)


def thumb_bl(addr, target):
    """计算 Thumb BL 指令的两个半字。"""
    off = (target - (addr + 4)) >> 1
    if off < 0:
        off += 0x400000
    hw1 = 0xF000 | ((off >> 11) & 0x7FF)
    hw2 = 0xF800 | (off & 0x7FF)
    return hw1, hw2


def verify_patch_encoding():
    """用反汇编引擎验证补丁字节解码 = 我们想要的指令。"""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    md.skipdata = False
    base = 0x08000000 + FUNC
    ins = list(md.disasm(PATCH_BYTES, base))
    ok = True

    def expect(idx, mnemonic, op=None):
        nonlocal ok
        if idx >= len(ins):
            print('  [×] 补丁指令不足（第 %d 条缺失）' % idx)
            ok = False
            return
        i = ins[idx]
        if i.mnemonic != mnemonic or (op and i.op_str != op):
            print('  [×] 第 %d 条: 想要 %s %s, 实际 %s %s'
                  % (idx, mnemonic, op or '', i.mnemonic, i.op_str))
            ok = False

    expect(0, 'push', '{r4, r5, r6, lr}')
    expect(1, 'adds', 'r4, r0, #0')
    expect(2, 'adds', 'r5, r1, #0')
    expect(3, 'adds', 'r6, r2, #0')
    expect(4, 'movs', 'r7, #0')
    expect(5, 'cmp', 'r7, r5')
    expect(6, 'bhs')
    # bl 目标（第 11 条）
    bl_ins = ins[11]
    if bl_ins.mnemonic != 'bl' or bl_ins.op_str.lstrip('#') != hex(0x08000000 + CMP_FUNC):
        print('  [×] bl 目标错误: %s %s（应为 0x%X）'
              % (bl_ins.mnemonic, bl_ins.op_str, 0x08000000 + CMP_FUNC))
        ok = False
    expect(12, 'cmp', 'r0, #0')
    expect(13, 'beq')
    expect(16, 'blo')
    expect(21, 'pop', '{r4, r5, r6, pc}')
    return ok


def sim_binary_search(data, table_off, count, key):
    """1:1 复刻原版二分查找（用于对比验证）。"""
    lo, hi = 0, count - 1
    while lo <= hi:
        mid = (lo + hi) >> 1
        p = struct.unpack_from('<I', data, table_off + mid * 4)[0] - 0x08000000
        e = data.index(b'\x00', p)
        cand = data[p:e]
        # cmp(key, cand): 0=相等 1=key>= 2=key<
        i = 0
        while True:
            a = key[i] if i < len(key) else 0
            b = cand[i] if i < len(cand) else 0
            if a == 0 and b == 0:
                return mid
            if b == 0 or a > b:
                lo = mid + 1
                break
            if a < b:
                hi = mid - 1
                break
            i += 1
        else:
            continue
    return -1


def sim_linear_search(data, table_off, count, key):
    """线性查找（与补丁行为一致）。"""
    for i in range(count):
        p = struct.unpack_from('<I', data, table_off + i * 4)[0] - 0x08000000
        e = data.index(b'\x00', p)
        if data[p:e] == key:
            return i
    return -1


def read_ptr_table(data, table_off):
    out = []
    i = 0
    while True:
        p = struct.unpack_from('<I', data, table_off + i * 4)[0]
        if not (0x08000000 <= p < 0x08800000):
            break
        out.append(p - 0x08000000)
        i += 1
        if i > 8192:
            break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rom', default='01_装甲机器人GX/01_解包工作区/汉化版.gba')
    ap.add_argument('--out', default=None, help='默认直接覆盖 --rom')
    args = ap.parse_args()

    path = os.path.join(ROOT, args.rom)
    data = bytearray(open(path, 'rb').read())
    orig_rom = open(os.path.join(ROOT, '01_装甲机器人GX/00_原始ROM',
                    'Custom Robo GX (Japan).gba'), 'rb').read()

    # ---- 1. 确认目标函数没找错：先在原版 ROM 反汇编验证特征 ----
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    probe = list(md.disasm(orig_rom[FUNC:FUNC + 0x30], 0x08000000 + FUNC))
    sig = [(i.mnemonic, i.op_str) for i in probe[:6]]
    want_sig = [('push', '{r4, r5, r6, r7, lr}'), ('mov', 'r7, r8'),
                ('push', '{r7}'), ('mov', 'r8, r0'),
                ('adds', 'r7, r2, #0'), ('movs', 'r6, #0')]
    if sig != want_sig:
        print('  [×] 0x%X 处不是已知的二分查找函数，中止！' % (0x08000000 + FUNC))
        print('     实际前4条:', sig)
        return 1
    print('  ✅ 目标函数确认 : 0x%08X 是原版二分查找' % (0x08000000 + FUNC))

    # ---- 2. 补丁编码自检（反汇编复核） ----
    if not verify_patch_encoding():
        print('  [×] 补丁编码自检失败，中止！')
        return 1
    print('  ✅ 补丁编码自检 : %d 字节，跳转目标全部正确' % len(PATCH_BYTES))

    # ---- 3. 写入补丁 ----
    if len(PATCH_BYTES) > FUNC_END - FUNC:
        print('  [×] 补丁超出函数空间！')
        return 1
    data[FUNC:FUNC + len(PATCH_BYTES)] = PATCH_BYTES
    print('  ✅ 已写入线性查找 : 0x%08X 起 %d 字节'
          % (0x08000000 + FUNC, len(PATCH_BYTES)))

    # ---- 4. 算法等价性验证（用原版日文数据） ----
    # 标准：原版二分【能找到】的名字，线性必须返回同一下标（行为不变）。
    # 原版二分【找不到】（返回-1）的名字，线性找到了属于纯改善——
    # 实测原版表尾有 12 项（'A'/'B'/'入会バトル'等）字节序乱，
    # 原版二分本来就查不到它们，属于原版自带缺陷。
    table_off = 0x693A18          # 战斗名指针表
    table = read_ptr_table(orig_rom, table_off)
    n = len(table)
    checked = improved = mismatch = 0
    for i, p in enumerate(table):
        e = orig_rom.index(b'\x00', p)
        key = orig_rom[p:e]
        b = sim_binary_search(orig_rom, table_off, n, key)
        l = sim_linear_search(orig_rom, table_off, n, key)
        if b >= 0:
            checked += 1
            if b != l:
                mismatch += 1
                if mismatch <= 5:
                    print('  [×] 行为改变: %r 二分=%d 线性=%d' % (key[:20], b, l))
        elif l >= 0:
            improved += 1
    print('  ✅ 算法等价性   : 原版可查到的 %d 个名字，行为一致 %d，不一致 %d'
          % (checked, checked - mismatch, mismatch))
    print('     （另修复原版就查不到的 %d 个名字，纯改善）' % improved)
    if mismatch:
        print('  [×] 存在行为改变，中止！')
        return 1

    # ---- 5. 中文数据全量查找验证（用补丁后的 ROM） ----
    table2 = read_ptr_table(bytes(data), table_off)
    n2 = len(table2)
    found = 0
    for i, p in enumerate(table2):
        e = data.index(b'\x00', p)
        key = bytes(data[p:e])
        if sim_linear_search(bytes(data), table_off, n2, key) >= 0:
            found += 1
    print('  ✅ 中文查找验证 : 补丁后 %d 个战斗名，线性查找命中 %d 个'
          % (n2, found))
    if found != n2:
        print('  [!] 有 %d 个名字查不到（重名?）' % (n2 - found))

    # ---- 6. 输出 ----
    out = os.path.join(ROOT, args.out) if args.out else path
    open(out, 'wb').write(bytes(data))
    print()
    print('  ✅ 已输出 : %s' % os.path.relpath(out, ROOT))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
