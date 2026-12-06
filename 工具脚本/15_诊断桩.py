# -*- coding: utf-8 -*-
"""
15_诊断桩.py —— Bug #3 动态诊断 v2：str 栈下溢时把 VM 状态打到死机画面上

原理：
  pop_str (0x0800A4A8) 在栈空时走 0x0800A4B6 原本加载「strスタックが空...」
  消息并调 0x080050A8 打印（进入致命错误屏，不返回）。
  本工具把那 6 字节改成 `bl 诊断桩`，诊断桩借用游戏自带的
  sprintf(0x0803DFE0) + 打印(0x080050A8) 在屏幕上输出：

    R7 = 崩溃现场 VM 基址（从桩保存的 r7 取，可判断是否多 VM 上下文）
    PC = [R7+0xC28]  脚本 PC（按现场基址算，不是写死 0x0200CDC8）
    LR = pop_str 调用者返回地址（pop_str 保存的 lr，在栈上 entry-4）
    S/I/C = str/int/call 栈深度
    M  = PC-2 .. PC+3 六个字节（看取指现场）

栈帧布局（entry = 桩入口时的 sp）：
  pop_str:  push {r4,r5,lr} → r4@entry-12 r5@entry-8 lr@entry-4
  桩:       push {r4,r5,r6,r7,lr} → 现场r4@entry-20 r5@-16 r6@-12 r7@-8 lr@-4
            sub sp,#0x120 → sp = entry-308
  所以: 现场 r7 = sp+0x12C，调用者 LR = sp+0x130
"""
import struct, os, sys, csv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC  = os.path.join(ROOT, '01_装甲机器人GX/01_解包工作区', '汉化版.gba')
DST  = os.path.join(ROOT, '01_装甲机器人GX/01_解包工作区', '汉化版_诊断.gba')

TRAMP_ADDR = 0x0800A4B6        # pop_str 栈空分支（6 字节）
TRAMP_OFF  = 0xA4B6
STUB_OFF   = 0x2A0E70          # ROM 空白区（原版全 0，0x151 字节）
STUB_ADDR  = 0x08000000 + STUB_OFF

SPRINTF    = 0x0803DFE0        # 游戏 sprintf(buf, fmt, ...)
PRINTLN    = 0x080050A8        # 游戏打印并进致命屏（不返回）

PC_OFF     = 0x00000C28        # PC 单元偏移 = VM基址 + 0xC28
ADDR_STRC  = 0x0200E950        # str 栈深度计数器
ADDR_INTC  = 0x0200CCC0        # int 栈深度计数器
ADDR_CALC  = 0x0200CDC4        # call 栈深度计数器

FMT = b'R7=%08X PC=%08X LR=%08X S=%02X I=%02X C=%02X M=%02X%02X%02X%02X%02X%02X'

# 原始 6 字节: ldr r0,[pc,#0x1c] (07 48) + bl 0x080050A8 (fa f7 f6 fd)
EXPECT = bytes([0x07, 0x48, 0xFA, 0xF7, 0xF6, 0xFD])


def emit_bl(code, addr, target):
    """Thumb BL 手工编码，返回新地址"""
    off = target - (addr + 4)
    assert -(1 << 24) <= off < (1 << 24), hex(off)
    hw1 = 0xF000 | ((off >> 12) & 0x7FF)
    hw2 = 0xF800 | ((off >> 1) & 0x7FF)
    code.extend(struct.pack('<HH', hw1, hw2))
    return addr + 4


def build_stub():
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)

    code = bytearray()
    addr = STUB_ADDR
    fixups = []             # (code偏移, 池序号)  待回填的 ldr rX,[pc,#imm]

    def emit(asm):
        nonlocal addr
        b, _ = ks.asm(asm, addr)
        code.extend(bytes(b))
        addr += len(b)

    def emit_ldr_lit(rt, word_idx):
        nonlocal addr
        fixups.append((addr, rt, word_idx))
        code.extend(b'\x00\x00')
        addr += 2

    # ---- 代码 ----
    emit('push {r4, r5, r6, r7, lr}')
    emit('sub sp, #0x120')
    # 现场 r7（VM 基址）= sp+0x12C
    emit('add r0, sp, #0x12C')
    emit('ldr r4, [r0]')
    # 调用者 LR = sp+0x130
    emit('add r0, sp, #0x130')
    emit('ldr r5, [r0]')
    # PC = [r4+0xC28]
    emit_ldr_lit(0, 0)                 # 0xC28
    emit('adds r0, r0, r4')
    emit('ldr r6, [r0]')
    # ---- 压变参（fmt 参数序：LR,S,I,C,M1..M6 → 逆序压栈：M6 最先, LR 最后）----
    emit('subs r0, r6, #2')
    emit('ldrb r1, [r0, #5]'); emit('push {r1}')                   # M6=PC+3
    emit('ldrb r1, [r0, #4]'); emit('push {r1}')                   # M5
    emit('ldrb r1, [r0, #3]'); emit('push {r1}')                   # M4
    emit('ldrb r1, [r0, #2]'); emit('push {r1}')                   # M3
    emit('ldrb r1, [r0, #1]'); emit('push {r1}')                   # M2=PC-1
    emit('ldrb r1, [r0]');     emit('push {r1}')                   # M1=PC-2
    emit_ldr_lit(0, 1); emit('ldrb r0, [r0]'); emit('push {r0}')   # C
    emit_ldr_lit(0, 2); emit('ldrb r0, [r0]'); emit('push {r0}')   # I
    emit_ldr_lit(0, 3); emit('ldrb r0, [r0]'); emit('push {r0}')   # S
    emit('push {r5}')                                              # LR
    # ---- r2=R7 r3=PC buf fmt 调 sprintf ----
    emit('adds r2, r4, #0')
    emit('adds r3, r6, #0')
    emit('add r0, sp, #24')
    emit('mov r7, r0')                 # 保存 buf
    emit_ldr_lit(1, 4)                 # FMT
    emit_bl(code, addr, SPRINTF); addr += 4
    emit('mov r0, r7')
    emit_bl(code, addr, PRINTLN); addr += 4
    emit('b .')

    # ---- 字面量池 ----
    while len(code) % 4:
        code.append(0)
    pool_base = STUB_ADDR + len(code)      # 用实际字节长度算，别用 addr（b . 后可能没对齐）
    fmt_off = pool_base + 5 * 4
    words = [PC_OFF, ADDR_CALC, ADDR_INTC, ADDR_STRC, fmt_off]
    for w in words:
        code.extend(struct.pack('<I', w))
    code.extend(FMT)
    code.append(0)
    while len(code) % 4:
        code.append(0)

    # 回填 ldr literal
    for ins_addr, rt, widx in fixups:
        base = (ins_addr + 4) & ~3
        target = pool_base + widx * 4
        imm = (target - base) // 4
        assert 0 <= imm <= 255, (hex(ins_addr), imm)
        hw = 0x4800 | (rt << 8) | imm
        i = ins_addr - STUB_ADDR
        code[i:i + 2] = struct.pack('<H', hw)

    return bytes(code)


def build_trampoline():
    off = STUB_ADDR - (TRAMP_ADDR + 4)
    assert -(1 << 24) <= off < (1 << 24), hex(off)
    hw1 = 0xF000 | ((off >> 12) & 0x7FF)
    hw2 = 0xF800 | ((off >> 1) & 0x7FF)
    return struct.pack('<HH', hw1, hw2) + b'\x00\xBF'   # bl + nop


def main():
    data = bytearray(open(SRC, 'rb').read())
    if data[TRAMP_OFF:TRAMP_OFF + 6] != EXPECT:
        print('!! 0x%X 处字节与预期不符: %s' % (TRAMP_OFF, data[TRAMP_OFF:TRAMP_OFF + 8].hex()))
        sys.exit(1)
    stub = build_stub()
    tramp = build_trampoline()
    print('诊断桩 %d 字节 @ 0x%08X（空白区容量 0x151）' % (len(stub), STUB_ADDR))
    assert len(stub) <= 0x151
    assert all(b == 0 for b in data[STUB_OFF:STUB_OFF + len(stub)]), '空白区非全零!'
    segs = list(csv.DictReader(open(os.path.join(ROOT, '01_装甲机器人GX/03_文本_原文译文',
        '扫描结果_Custom Robo GX (Japan).csv'), encoding='utf-8-sig')))
    for s in segs:
        a, b = int(s['偏移DEC']), int(s['偏移DEC']) + int(s['字节数'])
        if a < STUB_OFF + len(stub) and b > STUB_OFF:
            print('!! 与文本段重叠 0x%06X' % a); sys.exit(1)
    data[TRAMP_OFF:TRAMP_OFF + len(tramp)] = tramp
    data[STUB_OFF:STUB_OFF + len(stub)] = stub
    open(DST, 'wb').write(bytes(data))
    print('已生成 %s' % DST)
    # 自检反汇编
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    print('---- 跳板 ----')
    for i in md.disasm(bytes(tramp), TRAMP_ADDR):
        print('  %08X  %-6s %s' % (i.address, i.mnemonic, i.op_str))
    print('---- 诊断桩 ----')
    for i in md.disasm(stub[:110], STUB_ADDR):
        print('  %08X  %-6s %s' % (i.address, i.mnemonic, i.op_str))
    # 池校验
    pb = STUB_OFF + (pool_base := STUB_OFF + 0)  # placeholder
    return


if __name__ == '__main__':
    main()
