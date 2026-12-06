#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""79_动态字格POC3.py —— 动态字格 POC 系列生成器（当前版本 POC7d 双探针）

历史死因链：
  POC2：BSS 尾 2KB 是游戏回调表，常驻码被 init 清零 → 黑屏
  POC3：常驻码迁 126KB 洞成功，但手搓 GPUSTAT 等待死锁
  POC3b/c：仪表快照踩 MIPS 载入延迟槽（lw 后紧用目标寄存器）
  POC4：改调游戏自己的 LoadImage → 黑屏解决，但上传无形（数据恰同原字库）
  POC5：一次性 CB 方块 → 被开机字库页加载覆盖
  POC6：每 256 派发调 LoadImage ×148 次 0 生效 → 同步函数静默 return -1
  POC7：手动 PIO ×132 次 0 生效；首测黑屏 = 载荷越过 0x800F75B0（铁律）
  POC7c：参数劫持（rect/数据全换成我们的）×99 次 0 生效，但监听环证明
    rect 参数完全正确地进入了 LoadImage —— 静态分析到头
  POC7c 取证新发现：任务队列 32 对条带任务的源数据（0x801583B8 天空渐变）
    与 VRAM 条带目标区（黑底白点）不匹配；字库无 RAM 副本（CD 直传 VRAM）；
    全 VRAM 无任何 0x66 连贯块（偶/奇对齐都扫过）

POC7d（本版）= 双探针隔离变量，一次实测定位死因：
  探针1（每帧，条带1 y==480）：a0 → 我们的 CB rect(44,224,4,16)，保留游戏
    自己的 a1 数据 → 把条带数据写到"谢"格。验证【我们的 rect】可用性。
    若落地："谢"格 = 条带缓冲前 128B（彩色噪声），且 = RAM 0x801583B8 处。
  探针2（每帧，条带2 y==488）：a1 → 洞内 4KB 清零区，保留游戏自己的 a0
    rect → 把零写到 (0,488,256,8)。验证【我们的数据/DMA源】可用性。
    若落地：VRAM (0,488) 全黑（0x0000）。
  对照组（每 256 次其余调用）：a0=CB rect + a1=CB 0x66 数据 = POC7c 原方案。
  判读矩阵：
    探针1✓探针2✓ → LoadImage 完全可劫持，POC7c 失败 = 时机/覆盖问题
    探针1✓探针2✗ → DMA 从洞区读数失败（cache？）
    探针1✗探针2✓ → rect 有问题（钳位/写回？）
    双✗ → LoadImage 拒绝一切劫持（同步错误路径）→ 需捕获返回值
  MB: +0 counter +4 探针1数 +8 探针2数 +0xC cb数 +0x10 head

永久铁律：
  exe 零区 = 0x800F6C60~0x800F75B0（载荷限 2384B），0x800F75B0 起是
  真实游戏数据；环形缓冲等大块清零工作由搬运器运行时完成。

用法: python 79_动态字格POC3.py [输出目录]
"""
import os
import shutil
import struct
import sys

BASE = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/成品_动态字格POC7d'
EXE_LBA, SEC, USER = 23, 2352, 24
LINK = 0x800C0000

PC0_VA = 0x800C0B3C          # exe 入口（lui v0,0x800f / addiu v0,v0,0x5e0）
PC0_REPLAY_VA = 0x800C0B44
LOADER_VA = 0x800F6C60       # 搬运器（exe 文件零区）
RES_CODE = 0x800A0C00        # 载荷落点（126KB 洞）
CAVE_LIMIT = 0x800C0000
ZERO_END = 0x800F75B0        # exe 零区尽头（之后是真实游戏数据！）

LOADIMAGE_VA = 0x800D53E4    # PsyQ LoadImage(RECT* rc, u_long* data)
LI_ORIG0 = 0x27BDFFC0        # LoadImage 首条指令 addiu sp,sp,-0x40（重放用）
MB = 0x800A0840              # 仪表: +0 cnt +4 p1 +8 p2 +0xC cb +0x10 head
CB_RECT_VA = 0x800A0C00      # "谢"格 RECT {44,224,4,16}（LoadImage 口径 4 半字）
CB_DATA_VA = 0x800A0C08      # 128B 全 0x66
LOGGER_VA = 0x800A0C88       # 监听器代码（= CB_RECT+CB_DATA 之后的真实落点；j 绝对地址必须真实基址）
RING_VA = 0x800A1500         # 监听环形缓冲 128×16B=0x800B（7t：CB3 扩 64 槽后
                             # 尾=0x1D00，距零区 0x2000 有余量；7s 的 256 槽
                             # 尾 0x2200 越界覆盖零区 0x200B——花版帮凶之一）
ZERO_VA = 0x800A2000         # 4KB 全零区（探针2数据源，搬运器清零）
CB3_RECT_VA = 0x800A1D00     # 7t：大调用记录槽 head3（环后洞区，搬运器清零覆盖）
CB3_DATA_VA = 0x800A1D08     #      64 槽×16B → 0x2108
# ★7v：字库页命中专用环形槽。7u 实证 0x800A2000 起 198B 会被游戏自己的
#  上传任务队列占用（"126KB 洞"并非全空闲！），故 CB5 移到 0x800A3000：
#  7u 两份存档 E 节证明 0x800A3000~0x800C0000 全零，且落在搬运器
#  8KB 清零尾 0x800A3500 之内。
CB5_RECT_VA = 0x800A3000     # +0 hit3（字库页命中总数）, +4 备用
CB5_DATA_VA = 0x800A3008     #      32 槽×16B → 0x3208

# 80 号读取工具兼容字段
CANDS = [(0, 0)]
CELL_DX, CELL_DY = 44, 224   # 像素 x=44(=texel176=列11)，y=224(band12)
BLOCK_BYTE = 0x66

R = dict(zero=0, at=1, v0=2, v1=3, a0=4, a1=5, a2=6, a3=7,
         t0=8, t1=9, t2=10, t3=11, t4=12, t5=13, t6=14, t7=15,
         s0=16, s1=17, s2=18, s3=19, s4=20, s5=21, s6=22, s7=23,
         t8=24, t9=25, k0=26, k1=27, gp=28, sp=29, fp=30, ra=31)


def reg(x):
    return R[x[1:]] if isinstance(x, str) and x.startswith('$') else int(x)


def enc(mn, *a):
    if mn == 'nop':
        return 0
    if mn == 'lui':
        return (0x0F << 26) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'ori':
        return (0x0D << 26) | (reg(a[1]) << 21) | (reg(a[0]) << 16) | (a[2] & 0xFFFF)
    if mn == 'addiu':
        return (0x09 << 26) | (reg(a[1]) << 21) | (reg(a[0]) << 16) | (a[2] & 0xFFFF)
    if mn == 'slti':
        return (0x0A << 26) | (reg(a[1]) << 21) | (reg(a[0]) << 16) | (a[2] & 0xFFFF)
    if mn == 'lw':
        return (0x23 << 26) | (reg(a[2]) << 21) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'lh':
        return (0x21 << 26) | (reg(a[2]) << 21) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'sw':
        return (0x2B << 26) | (reg(a[2]) << 21) | (reg(a[0]) << 16) | (a[1] & 0xFFFF)
    if mn == 'sll':
        return (reg(a[1]) << 16) | (reg(a[0]) << 11) | ((a[2] & 0x1F) << 6)
    if mn in ('beq', 'bne'):
        return ((0x04 if mn == 'beq' else 0x05) << 26) | (reg(a[0]) << 21) | (reg(a[1]) << 16) | (a[2] & 0xFFFF)
    if mn in ('j', 'jal'):
        return ((0x02 if mn == 'j' else 0x03) << 26) | ((a[0] >> 2) & 0x03FFFFFF)
    if mn == 'andi':
        return (0x0C << 26) | (reg(a[1]) << 21) | (reg(a[0]) << 16) | (a[2] & 0xFFFF)
    if mn == 'srl':
        # 标准 SRL: rs 字段必须为 0（rs≠0 是 MIPS32R2 的 ROTR）
        return (reg(a[1]) << 16) | (reg(a[0]) << 11) | ((a[2] & 0x1F) << 6) | 2
    if mn == 'addu':
        return (reg(a[1]) << 21) | (reg(a[2]) << 16) | (reg(a[0]) << 11) | 0x21
    if mn == 'and':
        return (reg(a[1]) << 21) | (reg(a[2]) << 16) | (reg(a[0]) << 11) | 0x24
    raise ValueError(mn)


def asm(items, base):
    labels, addr = {}, base
    for it in items:
        if it[0]:
            labels[it[0]] = addr
        addr += 4
    out, addr = [], base
    for it in items:
        lbl, mn, args = it[0], it[1], list(it[2:])
        if mn in ('beq', 'bne'):
            tgt = labels[args[-1]] if isinstance(args[-1], str) else args[-1]
            args[-1] = (tgt - (addr + 4)) >> 2
            assert -0x8000 <= args[-1] < 0x8000, '分支超范围'
        elif mn in ('j', 'jal'):
            args[0] = labels[args[0]] if isinstance(args[0], str) else args[0]
        out.append(enc(mn, *args))
        addr += 4
    return out, labels


def build_loader(replay, pay_words):
    """搬运器：29 条指令固定长度；payload 紧随其后；
    清零仪表区 + 8KB（环形缓冲 4KB + 探针2零区 4KB）。
    ★载荷必须全部落在已验证零区 0x800F6C60~0x800F75B0（2384B）内！"""
    src = LOADER_VA + 29 * 4
    # ★非缓存镜像 0xA0000000 写入: CPU 写直达物理 RAM, 杜绝 DMA 读到过期缓存数据
    items = [
        ('LDR', 'lui', '$t0', src >> 16),
        (None, 'ori', '$t0', '$t0', src & 0xFFFF),
        (None, 'lui', '$t1', (0xA0000000 | RES_CODE) >> 16),
        (None, 'ori', '$t1', '$t1', RES_CODE & 0xFFFF),
        (None, 'ori', '$t2', '$zero', pay_words),
        ('CP', 'lw', '$t3', 0, '$t0'),
        (None, 'addiu', '$t0', '$t0', 4),
        (None, 'sw', '$t3', 0, '$t1'),
        (None, 'addiu', '$t1', '$t1', 4),
        (None, 'bne', '$t2', '$zero', 'CP'),
        (None, 'addiu', '$t2', '$t2', -1),
        (None, 'lui', '$t4', (0xA0000000 | MB) >> 16),
        (None, 'ori', '$t4', '$t4', MB & 0xFFFF),
        (None, 'sw', '$zero', 0, '$t4'),
        (None, 'sw', '$zero', 4, '$t4'),
        (None, 'sw', '$zero', 8, '$t4'),
        (None, 'sw', '$zero', 12, '$t4'),
        (None, 'sw', '$zero', 16, '$t4'),
        (None, 'lui', '$t5', (0xA0000000 | RING_VA) >> 16),
        (None, 'ori', '$t5', '$t5', RING_VA & 0xFFFF),
        (None, 'ori', '$t6', '$zero', 2048),      # 8KB = 2048 字
        ('ZL', 'sw', '$zero', 0, '$t5'),
        (None, 'addiu', '$t5', '$t5', 4),
        (None, 'bne', '$t6', '$zero', 'ZL'),
        (None, 'addiu', '$t6', '$t6', -1),
        ('V0L', 'lui', '$v0', (replay[0] >> 16) & 0xFFFF),
        (None, 'addiu', '$v0', '$v0', replay[0] & 0xFFFF),
        (None, 'j', PC0_REPLAY_VA),
        (None, 'nop',),
    ]
    words, labels = asm(items, LOADER_VA)
    i = (labels['V0L'] - LOADER_VA) // 4
    words[i] = replay[0]
    words[i + 1] = replay[1]
    return words


def build_logger(cb_rect_va, cb_data_va, zero_va, mode='probe', cb2_rect_va=0, cb2_data_va=0,
                 cb3_rect_va=0, cb3_data_va=0, cb4_rect_va=0, cb4_data_va=0):
    """LoadImage 入口钩（0x800D53E4，替换前两条指令 addiu sp,-0x40 / sw s1,0x24(sp)）：
    三种模式：
      'probe'  探针版（7d/7e）: y==480 → a0=CB_RECT（p1++）；y==488 → a1=ZERO（p2++）；
               其余每 256 次 → CB_RECT+CB_DATA（cb++）—— ★已证会毁调色板致黑屏，仅存档考证用
      'log'    日志版（7f）: 只计数+记录，不改任何参数
      'piggy'  搭车版（7g，已判死）: y==480 时嵌套调用 LoadImage(CB_RECT, CB_DATA)。
               ★实测 1807 次零落地 + 每帧触发地址错误异常 → 异常跳过路径落入
               GPU 任务队列清理分支 → 队列被刷 → HUD 图元丢失 → 底部白框。
               LoadImage 簿记依赖调用者上下文寄存器(v1)，钩子上下文无法复现，弃用。
      'cb'     ★7u/7v 零副作用诊断版（2026-11-06 定案，PIO 路线判死）:
               劫持点只用一条 j 旁路掉整段 PIO 体（保留为不可达死代码存档）：
               **零 VRAM 写入 / 零 GP1 触碰 / 零阻塞等待 / 不改 a0、a1**。
               只保留 ①cb++（证明钩子活着）②REC 环形日志
               ③BIGF 特殊上传捕捉（排除 y480/y488 调色板条带与
               a1==0x80068000 动画播放器）。
               ★7v 精确化：CB3 改为【启动首批 64 条】留档（7u 环形被
               后期贴图流冲掉启动期字库上传）；新增 CB5【字库页命中】
               32 槽环形，只记 rect.x<256 的上传。
               ★判死依据：7s（无保护 PIO 数据混流）与 7t（GP1(04h)=0 掐断
               在飞绘图 DMA 链）花版 VRAM 几乎逐字节一致（帧缓冲 0x66 半字
               18/18、谢格全零、真空洞全零），而 7c/7r 干净存档有 660/132 个
               0x66 → 花版 = 游戏自身纹理上传被破坏，与探针坐标/内容/保护
               序列均无关。运行时 PIO 在本作必然打断绘图 DMA，机制性不可行。
               ★战略转向 Plan C：寄生游戏自己的大块上传（L 节实证动画播放器
               每帧 20 条 24×240 从 0x80068000 上传且成功显示）。本版目标 =
               抓「字库页重传者」的 rect 与数据源 RAM 地址。
    环形记录 {ra, rect.xy, rect.wh}（劫持后口径）×256 到 RING_VA
    ★重放必须含两条被顶指令: addiu sp,-0x40 + sw s1,0x24(sp)（漏 sw s1 会把栈垃圾
      灌回调用者 s1 —— LoadImage 尾部 lw s1,0x24(sp) 恢复的是被跳过的保存槽）"""
    assert mode in ('probe', 'log', 'piggy', 'pio', 'cb')

    def cnt(off):
        return [(None, 'lw', '$t6', off, '$t0'), (None, 'nop',),
                (None, 'addiu', '$t6', '$t6', 1), (None, 'sw', '$t6', off, '$t0')]

    items = [
        ('L0', 'lui', '$t0', MB >> 16),
        (None, 'ori', '$t0', '$t0', MB & 0xFFFF),
        (None, 'lw', '$t1', 0x10, '$t0'),          # head
        (None, 'nop',),
        (None, 'lh', '$t3', 2, '$a0'),             # 传入 rect.y
        (None, 'nop',),
        # ---- p1: y==480 ----
        (None, 'ori', '$t4', '$zero', 480),
        (None, 'bne', '$t3', '$t4', 'L1'),
        (None, 'nop',),
    ]
    if mode == 'cb':
        # 7r：bit10 门控全量 PIO（2026-11-06 凌晨 7q 取证定案）。
        # ★7q 存档化验：count=0x29/0（每调用复位非累积）、截止线=进度+0xF0 吻合、
        #   远未超限 → 同步循环 ~41 次内就因 bit10=1 正常退出 → LoadImage 走到了
        #   PIO/DMA 段，但 4×16=32 字整除 16 → PIO 余数=0 → 纯 ch2 DMA，而 ch2
        #   每帧被游戏绘图链表占用 → CHCR 写入被忽略 → 零落地。游戏自己的
        #   256×8 条带（1024 字整除）同理 = 7k~7q 全部零落地的统一解释。
        # ★GP1(04h) 定性纠正：是 DMA 方向（0=关/2=CPU→GP0），非"暂停"。
        # ★7r 方案：放弃 ch2 DMA（本作永远抢不到），劫持点自己有界轮询 bit10
        #   （GPU 可接收块传输，存档证明可达），就绪 + ch2 空闲 → 全量 PIO 双探针。
        #   PIO 全 32 字无需 DMA，GPU 按序消化 FIFO，无 A0 饿死风险。
        #   遥测：MB+0x14=GPUSTAT@劫持；MB+0x1C=bit10 轮询剩余值（0xFFFF=首发即中
        #   …0x0001=边缘；0=超时未中）；CB2_DATA[1]=D2_CHCR@劫持（bit24=ch2 忙）。
        k1 = lambda va: 0xA0000000 | (va & 0x1FFFFFFF)
        items += [
            ('HJ', 'lw', '$t6', 4, '$t0'),             # p1（尚未自增）
            # ★7u（2026-11-06 决策）：PIO 路线判死 → 旁路整段劫持体。
            #   7s（无保护 PIO 数据混流）与 7t（GP1(04h)=0 掐断在飞绘图 DMA 链）
            #   花版 VRAM 几乎逐字节一致（帧缓冲 0x66 半字 18/18、谢格全零），
            #   证明与探针内容/坐标/保护序列都无关 = 运行时 PIO 在本作机制性不可行。
            #   本版零 VRAM 写入、零 GP1 触碰、零阻塞等待，只做情报收集。
            #   （下方 PIO 代码保留为历史存档，位于 j 之后=永不可达的死代码）
            ('Q7USKIP', 'j', 'Q7U'),
            (None, 'andi', '$t6', '$t6', 0x07),        # j 的延迟槽（无害）
            (None, 'bne', '$t6', '$zero', 'SK1'),      # 非 0 → 不劫持
            (None, 'nop',),
            # ---- 遥测1：GPUSTAT@劫持 → MB+0x14 ----
            (None, 'lui', '$t8', 0x1F80),
            (None, 'lw', '$t8', 0x0814, '$t8'),
            (None, 'sw', '$t8', 0x14, '$t0'),
            # ---- 遥测2：D2_CHCR → CB2_DATA[1]（kseg1）；bit24=忙 → 跳过 ----
            (None, 'lui', '$t8', 0x1F80),
            (None, 'lw', '$t8', 0x00A8, '$t8'),
            (None, 'nop',),
            (None, 'lui', '$t2', k1(cb2_data_va) >> 16),
            (None, 'ori', '$t2', '$t2', k1(cb2_data_va) & 0xFFFF),
            (None, 'sw', '$t8', 4, '$t2'),
            (None, 'srl', '$t8', '$t8', 24),
            (None, 'andi', '$t8', '$t8', 0x01),
            (None, 'bne', '$t8', '$zero', 'SK1'),      # ch2 忙 → 放行
            (None, 'nop',),
            # ---- 计数戳：CB_DATA[0] = cb（kseg1 写，PIO kseg1 读可见）----
            (None, 'lw', '$t5', 0xC, '$t0'),
            (None, 'nop',),
            (None, 'lui', '$t2', k1(cb_data_va) >> 16),
            (None, 'ori', '$t2', '$t2', k1(cb_data_va) & 0xFFFF),
            (None, 'sw', '$t5', 0, '$t2'),
            (None, 'lui', '$t2', k1(cb4_data_va) >> 16),
            (None, 'ori', '$t2', '$t2', k1(cb4_data_va) & 0xFFFF),
            (None, 'sw', '$t5', 0, '$t2'),
            # ---- 有界轮询 GPUSTAT bit10（≤0xFFFF 次 ≈ 数十 ms 封顶）----
            (None, 'lui', '$t4', 0x1F80),
            (None, 'ori', '$t4', '$t4', 0x1814),       # GPUSTAT（kseg1）
            (None, 'ori', '$t9', '$zero', 0xFFFF),     # 倒计时
            ('POLL', 'lw', '$v0', 0, '$t4'),
            (None, 'nop',),
            (None, 'andi', '$v0', '$v0', 0x400),
            (None, 'bne', '$v0', '$zero', 'FOUND'),
            (None, 'nop',),
            (None, 'addiu', '$t9', '$t9', -1),
            (None, 'bne', '$t9', '$zero', 'POLL'),
            (None, 'nop',),
            # 超时：MB+0x1C=0 标记，放行
            (None, 'sw', '$zero', 0x1C, '$t0'),
            (None, 'j', 'SK1'),
            (None, 'nop',),
            ('FOUND', 'sw', '$t9', 0x1C, '$t0'),       # 剩余值（iter=0xFFFF-值）
            # ---- GP1(04h)←0：关 DMA 馈送（防 PIO 字被算进在飞上传流=7s 花版根因）----
            (None, 'lui', '$t1', 0x1F80),
            (None, 'ori', '$t1', '$t1', 0x1814),       # GP1
            (None, 'lui', '$t2', 0x0400),
            (None, 'sw', '$t2', 0, '$t1'),
            # ---- PIO 探针1：谢格(44,224) ← CB_DATA（0x66+cb戳）----
            (None, 'lui', '$t1', 0x1F80),
            (None, 'ori', '$t1', '$t1', 0x1810),       # GP0
            (None, 'lui', '$t2', 0xA000),
            (None, 'sw', '$t2', 0, '$t1'),
            (None, 'lui', '$t2', 0x00E0),
            (None, 'ori', '$t2', '$t2', 0x2C),         # xy = 44 | 224<<16
            (None, 'sw', '$t2', 0, '$t1'),
            (None, 'lui', '$t2', 0x0010),
            (None, 'ori', '$t2', '$t2', 4),            # wh = 4 | 16<<16
            (None, 'sw', '$t2', 0, '$t1'),
            (None, 'lui', '$t5', k1(cb_data_va) >> 16),
            (None, 'ori', '$t5', '$t5', k1(cb_data_va) & 0xFFFF),
            (None, 'ori', '$t3', '$zero', 32),
            ('W2', 'lw', '$t2', 0, '$t5'),
            (None, 'nop',),
            (None, 'sw', '$t2', 0, '$t1'),
            (None, 'addiu', '$t5', '$t5', 4),
            (None, 'addiu', '$t3', '$t3', -1),
            (None, 'bne', '$t3', '$zero', 'W2'),
            (None, 'nop',),
            # ---- PIO 探针2：空洞格(96,224) ← CB2_DATA（0x77）----
            (None, 'lui', '$t2', 0xA000),
            (None, 'sw', '$t2', 0, '$t1'),
            (None, 'lui', '$t2', 0x00E0),
            (None, 'ori', '$t2', '$t2', 0x60),         # xy = 96 | 224<<16
            (None, 'sw', '$t2', 0, '$t1'),
            (None, 'lui', '$t2', 0x0010),
            (None, 'ori', '$t2', '$t2', 4),
            (None, 'sw', '$t2', 0, '$t1'),
            (None, 'lui', '$t5', k1(cb2_data_va) >> 16),
            (None, 'ori', '$t5', '$t5', k1(cb2_data_va) & 0xFFFF),
            (None, 'ori', '$t3', '$zero', 32),
            ('W3', 'lw', '$t2', 0, '$t5'),
            (None, 'nop',),
            (None, 'sw', '$t2', 0, '$t1'),
            (None, 'addiu', '$t5', '$t5', 4),
            (None, 'addiu', '$t3', '$t3', -1),
            (None, 'bne', '$t3', '$zero', 'W3'),
            (None, 'nop',),
            # ---- PIO 探针3：真空洞(384,0) ← CB4_DATA（0x88；游戏永不写区域，
            #      落地即持久 → 一锤定音分辨"落地后被覆盖"vs"命令被丢弃"）----
            (None, 'lui', '$t2', 0xA000),
            (None, 'sw', '$t2', 0, '$t1'),
            (None, 'lui', '$t2', 0),
            (None, 'ori', '$t2', '$t2', 0x180),        # ★7t xy = 384|0<<16 = 0x00000180
                                                       # 7s 曾误写 lui 0x180 = (0,24) 帧缓冲=黄框
            (None, 'sw', '$t2', 0, '$t1'),
            (None, 'lui', '$t2', 0x0010),
            (None, 'ori', '$t2', '$t2', 4),            # wh = 4 | 16<<16
            (None, 'sw', '$t2', 0, '$t1'),
            (None, 'lui', '$t5', k1(cb4_data_va) >> 16),
            (None, 'ori', '$t5', '$t5', k1(cb4_data_va) & 0xFFFF),
            (None, 'ori', '$t3', '$zero', 32),
            ('W4', 'lw', '$t2', 0, '$t5'),
            (None, 'nop',),
            (None, 'sw', '$t2', 0, '$t1'),
            (None, 'addiu', '$t5', '$t5', 4),
            (None, 'addiu', '$t3', '$t3', -1),
            (None, 'bne', '$t3', '$zero', 'W4'),
            (None, 'nop',),
            # ---- PIO 后有界等 GPU 消化（bits27:25 全 1 = 空闲态；
            #      防 GP1(01h) flush 在消化前吞掉命令）----
            (None, 'lui', '$t4', 0x1F80),
            (None, 'ori', '$t4', '$t4', 0x1814),
            (None, 'ori', '$t9', '$zero', 0xFFFF),
            ('CW', 'lw', '$v0', 0, '$t4'),
            (None, 'nop',),
            (None, 'srl', '$v0', '$v0', 25),
            (None, 'andi', '$v0', '$v0', 0x07),
            (None, 'addiu', '$v0', '$v0', -7),         # bits27:25==7 → 0
            (None, 'beq', '$v0', '$zero', 'CWEXIT'),
            (None, 'nop',),
            (None, 'addiu', '$t9', '$t9', -1),
            (None, 'bne', '$t9', '$zero', 'CW'),
            (None, 'nop',),
            ('CWEXIT', 'nop',),
            # ---- GP1(04h)←2：恢复 DMA 方向 CPU→GP0（原版 LoadImage 同款收尾）----
            (None, 'lui', '$t1', 0x1F80),
            (None, 'ori', '$t1', '$t1', 0x1814),
            (None, 'lui', '$t2', 0x0400),
            (None, 'ori', '$t2', '$t2', 0x02),
            (None, 'sw', '$t2', 0, '$t1'),
        ] + [('Q7U', 'nop',)] + cnt(0xC) + [
            ('SK1', 'j', 'P1INC'),
            (None, 'nop',),
        ]
    elif mode == 'probe':
        items += [(None, 'lui', '$a0', cb_rect_va >> 16),
                  (None, 'ori', '$a0', '$a0', cb_rect_va & 0xFFFF)]
    items += [('P1INC', 'nop',)] + cnt(4) + [(None, 'j', 'REC'), (None, 'nop',),
        # ---- p2: y==488 ----
        ('L1', 'ori', '$t4', '$zero', 488),
        (None, 'bne', '$t3', '$t4', 'L2'),
        (None, 'nop',)]
    if mode == 'probe':
        items += [(None, 'lui', '$a1', zero_va >> 16),
                  (None, 'ori', '$a1', '$a1', zero_va & 0xFFFF)]
    if mode == 'cb':
        # ---- 7q：cb2 a0/a1 劫持已禁用（7p 起禁用）。只保留 p2 计数。----
        items += cnt(0x18)
    items += cnt(8) + [(None, 'j', 'REC'), (None, 'nop',),
        # ---- 其余: probe 模式每 256 次 → CB+CB ----
        ('L2', 'j', 'REC'),
        (None, 'nop',),
        # ---- 记录 ----
        # ★7o 修复：PIO 路径会把 t1 当 GP1/GP0 基址用掉，REC 开头必须重载 head
        ('REC', 'lw', '$t1', 0x10, '$t0'),
        (None, 'nop',),
        (None, 'sll', '$t1', '$t1', 4),
        (None, 'lui', '$t2', RING_VA >> 16),
        (None, 'ori', '$t2', '$t2', RING_VA & 0xFFFF),
        (None, 'addu', '$t2', '$t2', '$t1'),
        (None, 'sw', '$ra', 0, '$t2'),
        (None, 'lw', '$t3', 0, '$a0'),
        (None, 'nop',),
        (None, 'sw', '$t3', 4, '$t2'),             # rect.xy
        (None, 'lw', '$t3', 4, '$a0'),
        (None, 'nop',),
        (None, 'sw', '$t3', 8, '$t2'),             # rect.wh
        (None, 'sw', '$a1', 12, '$t2'),            # a1 数据指针（劫持后口径）
        (None, 'lw', '$t1', 0x10, '$t0'),
        (None, 'nop',),
        (None, 'addiu', '$t1', '$t1', 1),
        (None, 'andi', '$t1', '$t1', 0x7F),        # 7t：128 槽（防溢出零区）
        (None, 'sw', '$t1', 0x10, '$t0'),          # head++
        # ---- ★7v 特殊上传捕捉（2026-11-06，7u 取证后的精确化）----
        #  7u 教训：CB3 是环形 64 槽，标题期 head3=200、对话期 1682，
        #  最后 64 条全是 x512~768 贴图流 / x320,y176 UI 小条 → 启动期
        #  的字库上传（若只发生一次）被彻底冲掉，无法判有无。
        #  7v 两路并行：
        #   ① CB3 = 启动【首批 64 条】留档（槽号=旧 head3，写满即止，不再覆盖）
        #   ② CB5 = 【字库页命中】环形 32 槽：rect.x < 256 的上传全记
        #      （字库页在 VRAM 左页 x0~128、y32~272；x320/512+ 噪声天然排除）
        #  两路都只写 RAM、不碰 a0/a1/GP0/GP1/VRAM，仍是 7u 零副作用基线。
        (None, 'lh', '$t5', 2, '$a0'),             # rect.y
        (None, 'nop',),
        (None, 'ori', '$t4', '$zero', 480),        # ①调色板条带 1（每帧 1 次）
        (None, 'beq', '$t5', '$t4', 'NOBIG'),
        (None, 'nop',),
        (None, 'ori', '$t4', '$zero', 488),        # ①调色板条带 2（每帧 1 次）
        (None, 'beq', '$t5', '$t4', 'NOBIG'),
        (None, 'nop',),
        # ②开场/过场动画播放器（a1==0x80068000）：每帧 20 条 24×240 竖条，
        #   7s/7t 曾把槽刷满，必须滤掉。
        (None, 'srl', '$t4', '$a1', 16),           # a1 高半字
        (None, 'ori', '$t3', '$zero', 0x8006),
        (None, 'bne', '$t4', '$t3', 'BIGKEEP'),
        (None, 'nop',),
        (None, 'j', 'NOBIG'),
        (None, 'nop',),
        ('BIGKEEP', 'lw', '$t1', 0, '$a0'),        # rect.xy（x 低半字）
        (None, 'nop',),
        (None, 'andi', '$t3', '$t1', 0xFFFF),      # $t3 = rect.x，全程保留
        (None, 'lui', '$t2', cb3_rect_va >> 16),
        (None, 'ori', '$t2', '$t2', cb3_rect_va & 0xFFFF),
        (None, 'lw', '$t5', 0, '$t2'),             # head3 旧值
        (None, 'nop',),
        (None, 'addiu', '$t6', '$t5', 1),
        (None, 'sw', '$t6', 0, '$t2'),             # head3++
        # ---- ① 首批 64 条留档（head3_old < 64 才写）----
        (None, 'slti', '$t4', '$t5', 64),
        (None, 'nop',),                         # R3000A: ALU→branch 保险间隔
        (None, 'beq', '$t4', '$zero', 'NOFIRST'),
        (None, 'nop',),
        (None, 'sll', '$t7', '$t5', 4),            # 槽偏移 = head3_old × 16
        (None, 'lui', '$t6', cb3_data_va >> 16),
        (None, 'ori', '$t6', '$t6', cb3_data_va & 0xFFFF),
        (None, 'addu', '$t7', '$t7', '$t6'),
        (None, 'sw', '$a0', 0, '$t7'),             # rect 指针
        (None, 'lw', '$t6', 0, '$a0'),
        (None, 'nop',),
        (None, 'sw', '$t6', 4, '$t7'),             # x|y
        (None, 'lw', '$t6', 4, '$a0'),
        (None, 'nop',),
        (None, 'sw', '$t6', 8, '$t7'),             # w|h
        (None, 'sw', '$a1', 12, '$t7'),            # 数据源指针
        ('NOFIRST', 'slti', '$t4', '$t3', 256),    # ② 字库页：rect.x < 256 ?
        (None, 'nop',),                         # R3000A: ALU→branch 保险间隔
        (None, 'beq', '$t4', '$zero', 'NOBIG'),
        (None, 'nop',),
        (None, 'lui', '$t2', CB5_RECT_VA >> 16),
        (None, 'ori', '$t2', '$t2', CB5_RECT_VA & 0xFFFF),
        (None, 'lw', '$t5', 0, '$t2'),             # hit3 旧值
        (None, 'nop',),
        (None, 'addiu', '$t6', '$t5', 1),
        (None, 'sw', '$t6', 0, '$t2'),             # hit3++
        (None, 'andi', '$t5', '$t5', 0x1F),        # 32 槽环形
        (None, 'sll', '$t5', '$t5', 4),
        (None, 'lui', '$t7', CB5_DATA_VA >> 16),
        (None, 'ori', '$t7', '$t7', CB5_DATA_VA & 0xFFFF),
        (None, 'addu', '$t7', '$t7', '$t5'),
        (None, 'sw', '$a0', 0, '$t7'),             # rect 指针
        (None, 'lw', '$t6', 0, '$a0'),
        (None, 'nop',),
        (None, 'sw', '$t6', 4, '$t7'),             # x|y
        (None, 'lw', '$t6', 4, '$a0'),
        (None, 'nop',),
        (None, 'sw', '$t6', 8, '$t7'),             # w|h
        (None, 'sw', '$a1', 12, '$t7'),            # 数据源指针
        ('NOBIG', 'nop',),
        # ---- 放行前动作 ----
        (None, 'lh', '$t3', 2, '$a0'),
        (None, 'nop',),
        (None, 'ori', '$t4', '$zero', 480),
        (None, 'bne', '$t3', '$t4', 'PASS'),
        (None, 'nop',),
    ]
    if mode == 'piggy':
        # 嵌套 LoadImage（已判死，仅存档考证用）
        items += [
            (None, 'addiu', '$sp', '$sp', 0xFFF4),     # -12
            (None, 'sw', '$ra', 0, '$sp'),
            (None, 'sw', '$a0', 4, '$sp'),
            (None, 'sw', '$a1', 8, '$sp'),
            (None, 'lui', '$a0', cb_rect_va >> 16),
            (None, 'ori', '$a0', '$a0', cb_rect_va & 0xFFFF),
            (None, 'lui', '$a1', cb_data_va >> 16),
            (None, 'ori', '$a1', '$a1', cb_data_va & 0xFFFF),
            (None, 'addiu', '$sp', '$sp', LI_ORIG0 & 0xFFFF),   # 重放 addiu sp,-0x40
            (None, 'sw', '$s1', 0x24, '$sp'),                   # 重放 sw s1,0x24(sp)
            (None, 'jal', LOADIMAGE_VA + 8),
            (None, 'nop',),
            (None, 'lw', '$ra', 0, '$sp'),
            (None, 'nop',),
            (None, 'lw', '$a0', 4, '$sp'),
            (None, 'nop',),
            (None, 'lw', '$a1', 8, '$sp'),
            (None, 'nop',),
            (None, 'addiu', '$sp', '$sp', 12),
        ]
    elif mode == 'pio':
        # 手工 GP0 PIO 上传（7j 非阻塞版）——7i 教训：裸死循环等 GPUSTAT bit22 会永久挂死
        # （游戏自己的等待循环里夹 jal 0x800D6298=DrawSync+超时计数，从不无限等）。
        # 改为每帧"看一眼"：CHCR 忙或 GPU 未就绪 → 直接放行跳过（下帧再试，不可能挂死）。
        # 仪表分段: MB+0x14=PIO入口数, +0x18=CHCR闲, +0x1C=GPU就绪→实际执行上传数
        kseg1 = lambda va: 0xA0000000 | (va & 0x1FFFFFFF)
        def cnt2(off):
            return [(None, 'lw', '$t6', off, '$t0'), (None, 'nop',),
                    (None, 'addiu', '$t6', '$t6', 1), (None, 'sw', '$t6', off, '$t0')]
        items += [
            ('PIO', 'lui', '$t1', 0xA1F8),
            (None, 'ori', '$t1', '$t1', 0x10A8),       # 0xA1F8010A8 = D2_CHCR 非缓存
            (None, 'lui', '$t5', 0x0100),              # bit24 掩码
            ('W0', 'lw', '$t2', 0, '$t1'),
            (None, 'nop',),
            (None, 'and', '$t2', '$t2', '$t5'),
            (None, 'bne', '$t2', '$zero', 'PASS'),     # DMA 忙 → 本帧跳过（非阻塞）
            (None, 'nop',),
        ] + cnt2(0x18) + [                             # +0x18: CHCR 闲次数
            # --- GPUSTAT bit22==1？（看一眼，未就绪→跳过）---
            (None, 'lui', '$t1', 0x1F80),
            (None, 'ori', '$t1', '$t1', 0x1814),       # GPUSTAT
            (None, 'lui', '$t5', 0x0040),              # bit22 掩码 0x00400000
            ('W1', 'lw', '$t2', 0, '$t1'),
            (None, 'nop',),
            (None, 'and', '$t2', '$t2', '$t5'),
            (None, 'beq', '$t2', '$zero', 'PASS'),     # GPU 未就绪 → 本帧跳过
            (None, 'nop',),
        ] + cnt2(0x1C) + [                             # +0x1C: 实际执行上传次数
            # --- GP1 清命令缓冲（LoadImage 原版同款）---
            (None, 'lui', '$t2', 0x0400),
            (None, 'sw', '$t2', 0, '$t1'),             # t1=0x1F801814=GP1
            # --- GP0 清 cache ---
            (None, 'lui', '$t1', 0x1F80),
            (None, 'ori', '$t1', '$t1', 0x1810),       # GP0
            (None, 'lui', '$t2', 0x0100),
            (None, 'sw', '$t2', 0, '$t1'),             # GP0 0x01000000 flush cache
            # --- CB_RECT 非缓存读 → GP0 头: 0xA0000000 / xy / wh ---
            (None, 'lui', '$t5', kseg1(cb_rect_va) >> 16),
            (None, 'ori', '$t5', '$t5', kseg1(cb_rect_va) & 0xFFFF),
            (None, 'lui', '$t2', 0xA000),              # GP0 数据传输命令
            (None, 'sw', '$t2', 0, '$t1'),
            (None, 'lw', '$t2', 0, '$t5'),
            (None, 'nop',),
            (None, 'sw', '$t2', 0, '$t1'),             # xy = x | y<<16
            (None, 'lw', '$t2', 4, '$t5'),
            (None, 'nop',),
            (None, 'sw', '$t2', 0, '$t1'),             # wh = w | h<<16
            # --- CB_DATA 非缓存读 → 32 数据字 ---
            (None, 'lui', '$t5', kseg1(cb_data_va) >> 16),
            (None, 'ori', '$t5', '$t5', kseg1(cb_data_va) & 0xFFFF),
            (None, 'ori', '$t3', '$zero', 32),         # 4hw×16行 = 128B = 32字
            ('W2', 'lw', '$t2', 0, '$t5'),
            (None, 'nop',),
            (None, 'sw', '$t2', 0, '$t1'),
            (None, 'addiu', '$t5', '$t5', 4),
            (None, 'addiu', '$t3', '$t3', -1),
            (None, 'bne', '$t3', '$zero', 'W2'),
            (None, 'nop',),
        ]
    items += [
        # ---- 放行（完整重放两条被顶指令）----
        ('PASS', 'addiu', '$sp', '$sp', LI_ORIG0 & 0xFFFF),  # addiu sp,-0x40
        (None, 'sw', '$s1', 0x24, '$sp'),                    # sw s1,0x24(sp)
        (None, 'j', LOADIMAGE_VA + 8),
        (None, 'nop',),
    ]
    return asm(items, LOGGER_VA)


def make_glyphs(fill=BLOCK_BYTE):
    """128B 全 fill：4bpp 每 nibble=fill低4位 → CLUT 实心方块
    0x66=nib6 近黑（谢格探针）；0x77=nib7 主体亮白（空洞探针，色彩不同便于肉眼分辨）"""
    return bytes([fill]) * 128


def rd_exe(path, off, n):
    f = open(path, 'rb')
    buf = bytearray()
    while len(buf) < n:
        s = EXE_LBA + off // 2048
        wi = off % 2048
        take = min(n - len(buf), 2048 - wi)
        f.seek(s * SEC + USER + wi)
        buf += f.read(take)
        off += take
    f.close()
    return bytes(buf)


def main():
    orig = struct.unpack('<2I', rd_exe(BASE, 0x800 + (PC0_VA - LINK), 8))
    assert orig[0] == 0x3C02800F and orig[1] == 0x244205E0, \
        'PC0 原指令异常: %08x %08x' % orig

    # 布局：载荷 = CB_RECT(8B) + CB_DATA(128B) + 监听器；大块清零由搬运器做
    LOADER_N = 29
    PAYLOAD_VA = LOADER_VA + LOADER_N * 4
    MODE = ('cb' if '--cb' in sys.argv else
            'pio' if '--pio' in sys.argv else
            'piggy' if '--piggy' in sys.argv else
            ('log' if '--logonly' in sys.argv else 'probe'))
    # 先构建一次拿监听器长度 → CB2~CB4 紧跟监听器之后（环之前）
    lwords0, _ = build_logger(CB_RECT_VA, CB_DATA_VA, ZERO_VA, mode=MODE)
    CB2_RECT_VA = LOGGER_VA + len(lwords0) * 4
    CB2_DATA_VA = CB2_RECT_VA + 8
    # 7t：CB3=大调用记录槽（运行时数据，无需 exe 源）——移出载荷放环后洞区，
    #     搬运器 8KB 清零（RING 0x1500~0x3500）已覆盖其初值。
    CB4_RECT_VA = CB2_DATA_VA + 128
    CB4_DATA_VA = CB4_RECT_VA + 8
    assert CB4_DATA_VA + 128 <= RING_VA, 'CB4 越界进环形缓冲区'
    assert CB3_DATA_VA + 64 * 16 <= 0x800A3500, 'CB3 越过搬运器清零区'
    # 7v：CB5 必须落在游戏实测不写、且搬运器清零覆盖的区
    assert CB5_RECT_VA >= ZERO_VA + 4096, 'CB5 与探针2零区重叠'
    assert CB5_DATA_VA + 32 * 16 <= RING_VA + 2048 * 4, 'CB5 越过搬运器清零区'
    lwords, _ = build_logger(CB_RECT_VA, CB_DATA_VA, ZERO_VA, mode=MODE,
                             cb2_rect_va=CB2_RECT_VA, cb2_data_va=CB2_DATA_VA,
                             cb3_rect_va=CB3_RECT_VA, cb3_data_va=CB3_DATA_VA,
                             cb4_rect_va=CB4_RECT_VA, cb4_data_va=CB4_DATA_VA)
    assert len(lwords) == len(lwords0), '两次构建长度不一致'
    print('监听器模式:', MODE)
    assert LOGGER_VA + len(lwords) * 4 <= RING_VA, '监听器越界进环形缓冲区'
    LOG_N = len(lwords)
    logger = struct.pack('<%dI' % LOG_N, *lwords)
    cb_rect = struct.pack('<4h', 44, 224, 4, 16)   # LoadImage RECT 口径（谢格=码0xCB）
    cb_data = make_glyphs(0x66)
    # 7p：CB2_RECT 运行时被征用为 a0/a1 暂存槽（初值仅为布局占位）；
    # 空洞探针格坐标 (96,224,4,16) 已烙成监听器立即数。CB2_DATA=0x77 填充+戳。
    cb2_rect = struct.pack('<4h', 96, 224, 4, 16)
    cb2_data = make_glyphs(0x77)
    # 7t：CB4=真空洞探针 (384,0)（坐标烙成监听器立即数；0x88 填充+cb 戳）
    cb4_rect = struct.pack('<4h', 384, 0, 4, 16)
    cb4_data = make_glyphs(0x88)
    assert len(cb_rect) == 8 and len(cb_data) == 128
    payload = (cb_rect + cb_data + logger + cb2_rect + cb2_data +
               cb4_rect + cb4_data)          # 7t：CB3 移出载荷（环后洞区）
    assert RES_CODE + 136 == LOGGER_VA, \
        '监听器落点漂移: 实际 0x%08x ≠ LOGGER_VA 0x%08x（钩子会跳错入口！）' \
        % (RES_CODE + 136, LOGGER_VA)
    assert RES_CODE + 136 + len(logger) == CB2_RECT_VA, 'CB2_RECT 落点漂移'
    assert RES_CODE + 136 + len(logger) + 136 == CB4_RECT_VA, 'CB4_RECT 落点漂移'
    PAY_WORDS = len(payload) // 4
    pay_end = PAYLOAD_VA + len(payload)
    assert pay_end <= ZERO_END, \
        '载荷越过零区尽头 0x800F75B0（游戏真实数据！）: 0x%08x' % pay_end
    print('CB_RECT@0x%08x  CB_DATA@0x%08x  监听器@0x%08x(%d条)  零区@0x%08x  环形@0x%08x'
          % (CB_RECT_VA, CB_DATA_VA, LOGGER_VA, LOG_N, ZERO_VA, RING_VA))
    print('payload %d 字  载荷尾 0x%08x（零区尽头 0x%08x）' % (PAY_WORDS, pay_end, ZERO_END))

    lwords = build_loader(orig, PAY_WORDS)
    assert len(lwords) == LOADER_N
    loader = struct.pack('<%dI' % LOADER_N, *lwords)
    RES_END = LOGGER_VA + LOG_N * 4
    assert RES_END <= CAVE_LIMIT, '常驻区越界 0x%X' % RES_END

    off_pc0 = 0x800 + (PC0_VA - LINK)
    off_loader = 0x800 + (LOADER_VA - LINK)
    off_li = 0x800 + (LOADIMAGE_VA - LINK)

    pc0_hook = struct.pack('<2I', enc('j', LOADER_VA), 0)
    li_hook = struct.pack('<2I', enc('j', LOGGER_VA), 0)
    orig_li = struct.unpack('<I', rd_exe(BASE, off_li, 4))[0]
    assert orig_li == LI_ORIG0, 'LoadImage 首条异常: %08x' % orig_li

    # ---- 7q 同步耐心补丁：7r 起撤销（7r 不走 LoadImage 路径；保留补丁会让
    #      游戏自己的条带调用大量"等 bit10→DMA 饿死"，徒增风险。原版快速 bail
    #      已被整个 7 系列证明无副作用）----
    SYNC_BAIL_VA = 0x800D62B8
    SYNC_CNT_VA = 0x800D62D8
    o1 = struct.unpack('<I', rd_exe(BASE, 0x800 + (SYNC_BAIL_VA - LINK), 4))[0]
    o2 = struct.unpack('<I', rd_exe(BASE, 0x800 + (SYNC_CNT_VA - LINK), 4))[0]
    exp1 = (0x05 << 26) | (3 << 21) | (0 << 16) | 0x0B   # bne v1,zero,+0xB → 0x800D62E8
    exp2 = (0x0F << 26) | (2 << 16) | 0x000F             # lui v0,0x000F
    assert o1 == exp1, '同步 bail 字异常: %08x (期望 %08x)' % (o1, exp1)
    assert o2 == exp2, '同步计数上限字异常: %08x (期望 %08x)' % (o2, exp2)
    print('== 同步补丁已撤销（7r 自包含，exe 仅 3 钩）==')

    print('== capstone 复核监听器 ==')
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 + capstone.CS_MODE_LITTLE_ENDIAN)
    n = 0
    for ins in md.disasm(logger, LOGGER_VA):
        n += 1
    assert n == LOG_N, 'capstone 在 0x%X 处中断（编码错误）' % (LOGGER_VA + n * 4)
    print('  %d 条指令全部可反汇编 OK' % n)

    # ---- 合成镜像 ----
    os.makedirs(OUT_DIR, exist_ok=True)
    out_t1 = os.path.join(OUT_DIR, 'Rockman 8 (CN) (Track 1).bin')
    shutil.copyfile(BASE, out_t1)
    with open(out_t1, 'r+b') as out:
        def wr(off, data):
            pos, buf = off, data
            while buf:
                s, wi = EXE_LBA + pos // 2048, pos % 2048
                take = min(len(buf), 2048 - wi)
                out.seek(s * SEC + USER + wi)
                out.write(buf[:take])
                pos += take
                buf = buf[take:]
        wr(off_loader, loader)
        wr(off_loader + len(loader), payload)
        wr(off_pc0, pc0_hook)
        wr(off_li, li_hook)

        secset = set()
        for off, n2 in ((off_loader, len(loader) + len(payload)),
                        (off_pc0, 8), (off_li, 8),
                        (0x800 + (SYNC_BAIL_VA - LINK), 4),
                        (0x800 + (SYNC_CNT_VA - LINK), 4)):
            for k in range(n2):
                secset.add(EXE_LBA + (off + k) // 2048)
        fixed = []
        import importlib.util as _u
        _spec = _u.spec_from_file_location('ps1', '99_公共/工具/31_PS1扇区校验.py')
        ps1 = _u.module_from_spec(_spec); _spec.loader.exec_module(ps1)
        for s in sorted(secset):
            out.seek(s * SEC)
            sb = bytearray(out.read(SEC))
            assert sb[15] == 2 and not (sb[18] & 0x20), 'LBA%d 非 Form1!' % s
            ps1.fix_sector(sb)
            out.seek(s * SEC)
            out.write(bytes(sb))
            fixed.append(s)
        assert len(fixed) == len(secset), '有扇区未修复'
        print('EDC/ECC 重算 %d 扇区: %s' % (len(fixed), fixed))

    with open(out_t1, 'rb') as f:
        assert rd_exe(out_t1, off_pc0, 8) == pc0_hook
        assert rd_exe(out_t1, off_li, 8) == li_hook
        assert rd_exe(out_t1, off_loader, len(loader)) == loader
        assert rd_exe(out_t1, off_loader + len(loader), len(payload)) == payload
        print('回读校验通过')
        for s in fixed:
            f.seek(s * SEC)
            sb = f.read(SEC)
            chk = bytearray(sb)
            ps1.fix_sector(chk)
            assert bytes(chk) == sb, 'LBA%d EDC 终检不符' % s
        print('EDC 终检通过')

    for i, t in enumerate(['Rockman 8 - Metal Heroes (Japan) (Track 2).bin',
                           'Rockman 8 - Metal Heroes (Japan) (Track 3).bin',
                           'Rockman 8 - Metal Heroes (Japan) (Track 4).bin'], start=2):
        shutil.copyfile('03_洛克人8/原版/' + t,
                        os.path.join(OUT_DIR, 'Rockman 8 (CN) (Track %d).bin' % i))
    cue = '''FILE "Rockman 8 (CN) (Track 1).bin" BINARY
  TRACK 01 MODE2/2352
    INDEX 01 00:00:00

FILE "Rockman 8 (CN) (Track 2).bin" BINARY
  TRACK 02 AUDIO
    INDEX 01 00:00:00

FILE "Rockman 8 (CN) (Track 3).bin" BINARY
  TRACK 03 AUDIO
    INDEX 01 00:00:00

FILE "Rockman 8 (CN) (Track 4).bin" BINARY
  TRACK 04 AUDIO
    INDEX 01 00:00:00
'''
    with open(os.path.join(OUT_DIR, 'Rockman 8 (CN).cue'), 'w', encoding='ascii', newline='\r\n') as f:
        f.write(cue)
    print('输出目录: %s' % OUT_DIR)


if __name__ == '__main__':
    main()
