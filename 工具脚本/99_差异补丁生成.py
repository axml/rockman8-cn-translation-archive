#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""99_差异补丁生成.py —— 《洛克人8》汉化版扇区级差异补丁（只发补丁，不发镜像）

PS1 Track1 是 2352B/扇区的 MODE2 镜像（约 390MB），IPS 上限 16MB 不适用，
本机也没有 xdelta/flips/PPF 工具，故用自包含格式：

    MM8PATCH1 = lzma.compress(
        b'MM8PATCH' + 原版sha256(32) + 原版size(u64LE)
                    + 成品sha256(32) + 成品size(u64LE)
                    + N(u32LE) + N*(LBA(u32LE) + 2352B 完整扇区) )

扇区整块替换（含 sync/header/EDC/ECC），应用端零依赖（只用标准库）。
原版与成品的 sha256 双向校验，防止拿错盘 / 补丁损坏。

用法：
  python 99_差异补丁生成.py 生成 <原版Track1.bin> <成品Track1.bin> <发布目录>
  python 99_差异补丁生成.py 验证 <原版Track1.bin> <补丁.mm8p>   # 应用并比对 sha256
"""
import os, sys, struct, hashlib, lzma, shutil

SEC = 2352
MAGIC = b'MM8PATCH'
ORIG_NAME = 'Rockman 8 - Metal Heroes (Japan) (Track 1).bin'
OUT_NAME = 'Rockman 8 (CN) (Track 1).bin'
PATCH_NAME = '汉化补丁.mm8p'

CUE = '''FILE "Rockman 8 (CN) (Track 1).bin" BINARY
  TRACK 01 MODE2/2352
    INDEX 01 00:00:00
FILE "Rockman 8 - Metal Heroes (Japan) (Track 2).bin" BINARY
  TRACK 02 AUDIO
    INDEX 00 00:02:00
    INDEX 01 00:02:00
FILE "Rockman 8 - Metal Heroes (Japan) (Track 3).bin" BINARY
  TRACK 03 AUDIO
    INDEX 00 00:02:00
    INDEX 01 00:02:00
FILE "Rockman 8 - Metal Heroes (Japan) (Track 4).bin" BINARY
  TRACK 04 AUDIO
    INDEX 00 00:02:00
    INDEX 01 00:02:00
'''

APPLY_PY = r'''# -*- coding: utf-8 -*-
"""一键应用《洛克人8》汉化补丁（零依赖，只用 Python 标准库）。
把「原版 4 个 Track bin」放到本文件同目录，双击 应用补丁.bat 即可。
"""
import os, sys, struct, hashlib, lzma, shutil

SEC = 2352
MAGIC = b'MM8PATCH'
HERE = os.path.dirname(os.path.abspath(__file__))
ORIG = 'Rockman 8 - Metal Heroes (Japan) (Track 1).bin'
OUT = 'Rockman 8 (CN) (Track 1).bin'
CUE = os.path.join(HERE, 'Rockman 8 (CN).cue')

CUE_TEXT = """FILE "Rockman 8 (CN) (Track 1).bin" BINARY
  TRACK 01 MODE2/2352
    INDEX 01 00:00:00
FILE "Rockman 8 - Metal Heroes (Japan) (Track 2).bin" BINARY
  TRACK 02 AUDIO
    INDEX 00 00:02:00
    INDEX 01 00:02:00
FILE "Rockman 8 - Metal Heroes (Japan) (Track 3).bin" BINARY
  TRACK 03 AUDIO
    INDEX 00 00:02:00
    INDEX 01 00:02:00
FILE "Rockman 8 - Metal Heroes (Japan) (Track 4).bin" BINARY
  TRACK 04 AUDIO
    INDEX 00 00:02:00
    INDEX 01 00:02:00
"""

def main():
    src_path = os.path.join(HERE, ORIG)
    if not os.path.exists(src_path):
        print('找不到原版 Track 1：%s' % src_path)
        print('请把原版 4 个轨道 bin 放到本文件所在目录。')
        return 1
    patch_path = os.path.join(HERE, '汉化补丁.mm8p')
    if not os.path.exists(patch_path):
        print('找不到补丁：%s' % patch_path)
        return 1

    raw = lzma.decompress(open(patch_path, 'rb').read())
    if raw[:8] != MAGIC:
        print('补丁格式不对'); return 1
    p = 8
    o_hash, o_size = raw[p:p+32], struct.unpack_from('<Q', raw, p+32)[0]; p += 40
    d_hash, d_size = raw[p:p+32], struct.unpack_from('<Q', raw, p+32)[0]; p += 40
    n = struct.unpack_from('<I', raw, p)[0]; p += 4
    print('原版 %d 字节, 补丁含 %d 个改动扇区' % (o_size, n))

    src = open(src_path, 'rb').read()
    if len(src) != o_size or hashlib.sha256(src).digest() != o_hash:
        print('★ 原版 Track 1 校验不符：请确认是日版原盘 SLPS-00630，且未被修改过。')
        return 1
    print('原版校验通过')

    out = bytearray(src)
    for i in range(n):
        lba = struct.unpack_from('<I', raw, p)[0]; p += 4
        sec = raw[p:p+SEC]; p += SEC
        out[lba*SEC:lba*SEC+SEC] = sec
    out = bytes(out)
    if len(out) != d_size or hashlib.sha256(out).digest() != d_hash:
        print('★ 生成的成品校验不符，补丁或原版可能损坏'); return 1

    dst = os.path.join(HERE, OUT)
    with open(dst, 'wb') as f: f.write(out)
    with open(CUE, 'w', encoding='utf-8', newline='\n') as f: f.write(CUE_TEXT)
    print('成品校验通过 ✓')
    print('已生成：%s' % dst)
    print('已生成：%s' % CUE)
    print()
    print('用 DuckStation 加载 Rockman 8 (CN).cue 即可。')
    print('注意：Track 2/3/4 三个音轨请保留原版文件名，与 cue 放在同一目录。')
    return 0

if __name__ == '__main__':
    sys.exit(main())
'''

BAT = r'''@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=C:\Users\axmls\.workbuddy\binaries\python\envs\hanhua\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" "应用补丁.py"
echo.
pause
'''

README = '''《洛克人8》完全汉化补丁 · 界面汉化版 r3.3（选项排布恢复原样）
（统一字模 v8 + 块尾占位排版 + LOAD / SAVE 界面汉化 + 图标复原 + 叠字修正）
=====================================================

【这是什么】
一个只含「改动扇区」的补丁文件，不含任何游戏镜像。
法律上不传播 ROM：需要你自己准备日版原盘 SLPS-00630。

【怎么用（Windows）】
1. 把原版 4 个轨道文件放到本目录：
     Rockman 8 - Metal Heroes (Japan) (Track 1).bin
     Rockman 8 - Metal Heroes (Japan) (Track 2).bin
     Rockman 8 - Metal Heroes (Japan) (Track 3).bin
     Rockman 8 - Metal Heroes (Japan) (Track 4).bin
2. 双击「应用补丁.bat」。
3. 脚本会校验原版 SHA256，生成：
     Rockman 8 (CN) (Track 1).bin
     Rockman 8 (CN).cue
4. 用 DuckStation / 实机加载 Rockman 8 (CN).cue。

Track 2/3/4 是 CD-DA 音乐，游戏内容未改动，直接沿用原版文件。
如果没装 Python，脚本会尝试系统 python；本机已配置专用环境，一般直接可用。

【这一版改了什么】
· 13 个文本区共 221 句中文化，译文保持「原汁原文」，未做任何同义压缩。
· 采用分区码表零扩容方案：剧情对话用 COMNCHAR 字库，
  研究所 + 部件说明用 LABO 字库；两份字库内容不同、码位共享。
· 蓝框全部文本也已汉化：研究所主菜单四项、17 个部件名称、
  确认/取消按钮、数量「4个/5个/6个/7个」，共 28 段字符记录表。
  这些文本不在 13 区里，而是 LABO.PAC @0xBBF0..0xBEE8 的
  每字符 4 字节排版记录，通过 GDB 动态调试定位后逐段改写。
· 补 13 个菜单专用汉字字模。

★ 本版核心改动（用户实机反馈 5 处 + 第二轮 2 处后修正）：
  A. 字模：全部 298 个汉字字模（COMNCHAR 115 格 + LABO 183 格）统一换成
     simsun.ttc 12px 点阵；「一」这类 bbox 只有 1px 高的扁字原先贴底 r15
     渲染成一条底部横线（像下划线），现与其它汉字视觉中线对齐：
     常规汉字 12px 字形占 r4..r15，中线 r9~r10，扁字也落在 r9。
  B. 排版：修正空行 / 孤立标点 / 短行断行，**译文一个字都没改**
     （显示文本清单与 v1 逐行一致）。
     根因：原版每个日文 text run 被一对 fc 包围 = 一个硬换行显示行；
     译文 CSV 里某些行「中文」为空（语气助词已并入上一行），
     文字被丢弃但换行码保留 → 实机出现空行 / 句号独占一行。
     中文比日文短却沿用原文换行骨架 → 短尾巴单独占一行。
     现按统一规则处理：连续两个行间隔压成一个、孤立标点接回上行、
     后段 ≤6 字宽且合计 ≤16 字宽则并成一行；剧情对白不做短行合并。
     共 193 处修正（消除空行 24 / 孤立标点 46 / 合并短行 123），
     12 个文本区 221 块，移动 579 个行间隔到块尾占位。

  ★★ 第二轮修正（2026-11-09 用户实机反馈后）：
  · 上一版把行间隔**直接删掉**，部件说明块内 fc 变少，白框按固定行数
    渲染时行数不够，解析器越过块尾读到相邻下一块，把别的部件说明
    第一行画到白框外面（串块）。现改为把多余行间隔**移到块尾占位**
    （不删除）：块内排版依旧紧凑，17 个部件块的 fc 数与修正前逐块
    完全一致，引擎读满行数即停，串块消失。
  · 「一」曾按整个 16 行字格居中（r7），比周围汉字偏上 2~3 行；
    现改为按 12px 汉字字框居中（r9），与「次 / 切 / 炮」等字中线一致。
  详见「排版修正清单.txt」「五处问题对照.png」。

★ 统一字模 v8：译文、码表、菜单记录表一字未改。
  旧字模是「黑体超采样 → Zhang-Suen 1px 骨架细化 + 亮灰伴随」，
  复杂汉字会塌笔（如「量」变成漏斗），且蓝框调色板下伴随像素隐形，
  只剩 1px 细线 → 就是「缺笔画、看不清」的根因。
  新字模用 simsun.ttc 12px 明朝体点阵，按真实 bbox 收进 12x12 框、
  常规字底对齐 r15、扁字按 12px 字框中线 r9；不做任何细化，
  只输出 nib7（白框/蓝框两种调色板下都可见）。
  246 个汉字全量审阅：0 个缺字、0 个方框、0 个塌笔，平均 48.6 笔素/字。
  原版假名、标点、数字、字母、▲ 及空白格逐字节保持不变。
  详见「字模替换清单.txt」「统一字模预览.png」「新旧字模对比.png」。

★★ 第三轮新增（2026-11-11）：LOAD / SAVE 界面汉化
  · 用户反馈「设置选项菜单和存档页面」仍是日文。取证发现这几页的文字
    不是普通文本码流，也不是整页预渲染贴图，而是
    「逐字符 4 字节记录表」+「第三套界面日文字库」：
      STDATA/OVER.PAC @0xc000 / STDATA/LABO.PAC @0x50800（两份完全相同）
      LABO.PAC @0xa1d0..0xacf4 的 58 条记录链，OVER.PAC 另有一份副本
  · 实机哨兵验证：把记录链码位全改 0x00，问句当场变成「あああ…」；
    改 0x20 变成「むむむ…」→ 记录表确为文字来源，且用的是独立日文字库。
  · 本版把 53 条界面词条全部译为中文（LOAD / SAVE 两页的问句、
    记忆卡条目、数据条目、确定/取消、格式化提示、错误提示等），
    79 个不同汉字 + 1 个中文问号放进低码位假名区 0x20..0x78，
    两套界面字库同步重绘为 simsun 12px 点阵（与正文同一渲染器）。
    译文「原汁原文」，未压缩、未删字；译文短于日文的链多余位置
    一律填空白格占位，**记录条数 / 位置 / 间距 / 属性逐字节不变**。
  · 数字 1/2/3、↑、？ 与 ○× 按键图标沿用原版字模，不作改动。
  · 界面字库在运行时 RAM / VRAM 中均无线性副本（CPU 软件渲染、
    开机重排），故必须改盘；改即时存档做热补丁无效。
  · 详见「界面汉化清单.txt」「界面词条预览.png」。

★★ 第三轮 r2 修正（2026-11-11 用户实机反馈后）：
  · 用户读档页截图发现：底部键位提示处出现蓝字「行」「记」、
    白框内出现「备2」、问句末尾有糊字。根因是 r1 把 49 个汉字
    分配进了 0x94 以上的「图标/符号区」——这些码位由运行时硬编码
    引用，不在 58 条词条链里，所以「记录表未使用」不等于「没用」：
      0xc5 / 0xc7 = ○ / × 按键图标，0x94 = 数量图标，0x9f = 省略号。
    字模被重绘后，图标位置就显示成了汉字。
  · 修正：界面字库 0x94..0xdf 共 76 格逐字节恢复原版、一格不动；
    全部汉字与中文问号改放 0x20..0x93 的假名/汉字区；
    空白占位格改用低区 0x58，原 0x9f 恢复；「？」不再沿用原版
    多级灰字模，改用统一字模渲染的中文问号。
  · 全量排查：图标区 76 格与原版 0 处差异；53 条译文逐字回读
    0 处异常；链尾空白格一致；译文、链长、attr / dx / dy 全未改动。
  · 详见「图标区恢复对照.png」「界面汉化清单.txt」。

★★ 第三轮 r3 修正（2026-11-11 用户第二次实机反馈后）：
  · 键位图标、白框「收集的螺丝 □2」已确认恢复；剩余问句末尾
    「据」和「取」糊在一起。根因：LABO.PAC 记录表里链25「ロード」
    三格的 (dx, dy, 码位) 与链24「どのデータをロードしますか？」
    第 7~9 格完全相同 —— 这是同一批字的「重复绘制层」。原版两处
    码位一致，叠画同一个字看不出来；r1/r2 把链25 当成独立词条
    译成「读取」，同一坐标写上「据/？」与「读/取」→ 叠字。
    本版让链25 跟随链24，不再独立翻译。全量扫描 58 条链，
    只有这一组是「整条链复刻另一链连续片段」，其余 4 组
    （链5⊂48、6⊂49、47⊂51、51⊂47）是不同页面并列词条，保持独立译文。
  · 顺带修掉一个隐患：r1/r2 按「码位序列」匹配 OVER.PAC 记录表副本，
    而链2/7、3/8、25/52、46/50、47/51 的序列完全相同，会被误配到
    同一位置。实测两份记录表是固定偏移顺序副本（LABO 偏移 - 0x9534），
    本版改为按偏移一一对应，58/58 条全部同步，消除误配。
  · 问号字模：simsun 12px 全角「？」在本渲染器下会变成两条竖列的
    畸形字，改用手工 12x12 点阵纯 nib7 问号，清晰且与中文点阵统一。
  · 详见「叠字修正对照.png」「界面汉化清单.txt」。

★★ 第三轮 r3.3（2026-11-11 11:47 用户第三次实机反馈，本版）：
  · 用户截图确认「要读取哪个数据？」已完全正常 —— 叠字与问号修复通过，
    「收集的螺丝 □2」、键位 ○/× 图标也都正常。
  · r3.2 曾给链 2/3/7/8 各加一个前导空白格，试图让选记忆卡页
    「记忆卡1/2」与「不读取」首字对齐；实机看仍未对齐，用户明确表示
    「调整起来很困难就不用对齐了，恢复原样吧」。
  · 本版取消该前移：链 2/3/7/8 的码位序列回到 r2 原样（首格即译文
    首字、链尾补空白）。dx / attr / dy 本来就从未改动，译文一字未改。
  · 除这一处外，图标复原、53 条中文词条、81 格界面字模、手工问号、
    链25 重复层、OVER 固定偏移同步全部保持 r3.2 定案不动。

· 所有改动扇区的 EDC/ECC 均已重算并校验通过，见「扇区差异清单.txt」。

【实机验收】
第一轮：研究所主菜单、部件列表、部件说明页、购买确认页、开场剧情对话
均已截图核对：白框译文与蓝框中文全部通顺可读，笔画饱满完整。
第二轮（串块 / 「一」位置）已通过离线字节级校验：17 个部件块 fc 数
逐块恢复到修正前水平、98 号回读 221 句全通过、EDC 不符 0 个，
之后已由用户实机确认 5 处问题全消。
第三轮 r1：冷启动实机开场动画正常、无黑屏花屏；用户已实机进入读档页，
确认 53 条词条全部显示中文（译文与排版没问题），同时发现图标被覆盖。
第三轮 r2：用户实机确认键位图标、螺丝数量已恢复，问句末尾仍有叠字。
第三轮 r3.2：用户实机确认「要读取哪个数据？」句末已清晰、读取页
（含「收集的螺丝 □2」）完全正常；仅选项首字对齐尝试未达预期。
第三轮 r3.3（本版）：按用户要求回退选项前移，其余一律不动。
自行冷启动复验：logo 与开场动画正常推进，无黑屏 / 花屏 / 卡死。
98 号回读 221 句 / 越界乱码 0 / 区尾与原版一致 / EDC 不符 0；
界面字库 81 格、58 条链 + 58 条 OVER 副本逐字回读全通过；
图标区 76 格与原版 0 差异；重复绘制层逐格一致；补丁独立应用逐字节一致。
选项首字不再强求对齐（原版日语下这两行也各自居中），按用户要求恢复原样。
图标上的英文（UP / EXIT / Auto）是原版贴图，不是文本，保持原样。

【仍需留意】
· OPTION 设置页的菜单文字烘焙在贴图里，不在这套逐字符记录表内，
  本轮未汉化，仍是日文；后续需单独做贴图擦除重绘。
· 本作全场景文本量很大，除上述画面外的其它菜单/选项画面
  未逐屏巡查；若发现读不通的地方，请把截图和即时存档发回。
· Track 2/3/4 是 CD-DA 音乐，游戏内容未改动，直接沿用原版文件。

【文件清单】
  汉化补丁.mm8p        差异补丁（lzma 压缩，含双向 SHA256 校验）
  应用补丁.py / .bat    一键应用
  Rockman 8 (CN).cue    生成后的 cue（应用脚本也会再写一次）
  显示文本清单.txt      13 区全部实际显示文本，可核对译文
  蓝框汉化清单.txt      28 段菜单/部件名记录表与译文
  字模替换清单.txt      298 格重绘清单与渲染规格
  统一字模预览.png      用新字模渲染的三句实际译文
  新旧字模对比.png      实机截图：旧 v7 字模 vs 新统一字模
  排版修正清单.txt      193 处控制码修正逐处记录
  五处问题对照.png      用户反馈 5 处的新旧逐句对照
  排版排查报告.txt      全量排查：空行/孤立标点/短行/缺字
  界面汉化清单.txt      53 条 LOAD/SAVE 词条日文→中文对照
  界面词条预览.png      新界面字库渲染的五句实际译文
  图标区恢复对照.png    r2 修正：○× / 数量 / 数字图标的原版与复原对照
  叠字修正对照.png      r3 修正：修复前后问句渲染对照
  扇区差异清单.txt      改动扇区 LBA 一览
  ★镜像在哪.txt        找不到 bin 时先看这个
'''


WHERE_ARE_BINS = '''★ 先读这个：为什么这里只有 cue，bin 在哪？
=====================================================

本目录是「补丁发布包」，按「只发补丁、不传播游戏镜像」的原则，
**故意不含任何 bin 文件**。所以直接加载这里的 Rockman 8 (CN).cue
一定会失败（模拟器找不到 Track 1~4）。这是正常的，不是文件丢失。

有两种用法：

【A. 只想直接玩（推荐，本机已经做好）】
   打开同级目录：

       ..\\★直接游玩_界面汉化版\\

   里面 4 个 bin + cue 全部齐备，请双击该目录里的
   「★一键启动中文版.bat」（或把它的 cue 拖进模拟器窗口）。
   ★ 不要从 DuckStation 游戏列表里点「洛克人8」——列表扫描的是
   桌面 PS1 ROM 目录，里面只有旧的部分汉化 CHD 和日文原版。
   ★ 也不要按 F1 读旧即时存档：存档按游戏编号共用，会把旧字模
   带回来，看起来像镜像没换。旧存档已备份移走。

【B. 想把补丁应用到自己的原版盘】
   1. 把日版原盘 SLPS-00630 的 4 个文件复制到本目录：
        Rockman 8 - Metal Heroes (Japan) (Track 1).bin
        Rockman 8 - Metal Heroes (Japan) (Track 2).bin
        Rockman 8 - Metal Heroes (Japan) (Track 3).bin
        Rockman 8 - Metal Heroes (Japan) (Track 4).bin
   2. 双击「应用补丁.bat」（会校验原版 SHA256）
   3. 生成 Rockman 8 (CN) (Track 1).bin + Rockman 8 (CN).cue
   4. 加载 Rockman 8 (CN).cue

注意：应用脚本生成的 cue 里，Track 1 引用新生成的中文版文件，
Track 2/3/4 仍引用原版日文名的音轨文件 —— 这 3 个原版文件
必须留在本目录，删掉就没音乐 / 加载不了。
'''


def sha(b):
    return hashlib.sha256(b).digest()


def make(orig_path, fin_path, outdir):
    src = open(orig_path, 'rb').read()
    dst = open(fin_path, 'rb').read()
    if len(src) != len(dst):
        raise RuntimeError('原版与成品长度不一致')
    if len(src) % SEC:
        raise RuntimeError('镜像长度不是 2352 的整数倍')

    diff = []
    total = len(src) // SEC
    for lba in range(total):
        a = src[lba*SEC:(lba+1)*SEC]
        b = dst[lba*SEC:(lba+1)*SEC]
        if a != b:
            diff.append((lba, b))
    print('扫描 %d 扇区，差异 %d 个' % (total, len(diff)))

    body = bytearray(MAGIC)
    body += sha(src) + struct.pack('<Q', len(src))
    body += sha(dst) + struct.pack('<Q', len(dst))
    body += struct.pack('<I', len(diff))
    for lba, sec in diff:
        body += struct.pack('<I', lba) + sec
    packed = lzma.compress(bytes(body), preset=9)
    print('补丁原始 %d KB → 压缩后 %d KB' % (len(body)//1024, len(packed)//1024))

    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, PATCH_NAME), 'wb') as f:
        f.write(packed)
    with open(os.path.join(outdir, '应用补丁.py'), 'w', encoding='utf-8') as f:
        f.write(APPLY_PY)
    with open(os.path.join(outdir, '应用补丁.bat'), 'w', encoding='utf-8') as f:
        f.write(BAT)
    with open(os.path.join(outdir, '使用说明.txt'), 'w', encoding='utf-8') as f:
        f.write(README)
    with open(os.path.join(outdir, 'Rockman 8 (CN).cue'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(CUE)
    with open(os.path.join(outdir, '扇区差异清单.txt'), 'w', encoding='utf-8') as f:
        f.write('原版 → 成品 差异扇区一览（共 %d 个，每扇区 2352B，含 EDC/ECC）\n' % len(diff))
        f.write('原版 SHA256 %s\n' % sha(src).hex())
        f.write('成品 SHA256 %s\n\n' % sha(dst).hex())
        for lba, _ in diff:
            f.write('  LBA %6d   文件偏移 %#x\n' % (lba, lba*SEC))
    fin_dir = os.path.dirname(fin_path)
    # 附文本清单：优先用本次成品目录的校验产物，回退到 v1
    cl = os.path.join(fin_dir, '显示文本清单.txt')
    if not os.path.exists(cl):
        cl = '03_洛克人8/成品_原汁原文版1/显示文本清单.txt'
    if os.path.exists(cl):
        shutil.copy(cl, os.path.join(outdir, '显示文本清单.txt'))
    for name in ('蓝框汉化清单.txt', '字模替换清单.txt'):
        srcf = os.path.join(fin_dir, name)
        if not os.path.exists(srcf) and name == '蓝框汉化清单.txt':
            srcf = '03_洛克人8/成品_完全汉化版3/' + name
        if os.path.exists(srcf):
            shutil.copy(srcf, os.path.join(outdir, name))
    for name, srcf in (('统一字模预览.png', '03_洛克人8/_dbg/字模审阅/统一字模_实际句子.png'),
                      ('新旧字模对比.png', '03_洛克人8/_dbg/qa_v4_新旧对比.png'),
                      ('五处问题对照.png', '03_洛克人8/_dbg/qa_v5_五处对照.png'),
                      ('排版排查报告.txt', '03_洛克人8/_dbg/排版排查报告.txt')):
        if os.path.exists(srcf):
            shutil.copy(srcf, os.path.join(outdir, name))
    fixlist = os.path.join(fin_dir, 'Rockman 8 (CN) 排版修正清单.txt')
    if os.path.exists(fixlist):
        shutil.copy(fixlist, os.path.join(outdir, '排版修正清单.txt'))
    # 第三轮产物：优先用本次成品目录里由 108/109 号生成的资产
    for name in ('界面汉化清单.txt', '界面词条预览.png',
                 '图标区恢复对照.png', '叠字修正对照.png'):
        srcf = os.path.join(fin_dir, name)
        if os.path.exists(srcf):
            shutil.copy(srcf, os.path.join(outdir, name))
    if not os.path.exists(os.path.join(outdir, '界面词条预览.png')):
        ui_prev = '03_洛克人8/_dbg/ui_phase3_text_preview.png'
        if os.path.exists(ui_prev):
            shutil.copy(ui_prev, os.path.join(outdir, '界面词条预览.png'))
    with open(os.path.join(outdir, '★镜像在哪.txt'), 'w', encoding='utf-8') as f:
        f.write(WHERE_ARE_BINS)
    print('发布目录：%s' % outdir)
    return packed, sha(src), sha(dst), len(diff)


def verify(orig_path, patch_path):
    src = open(orig_path, 'rb').read()
    raw = lzma.decompress(open(patch_path, 'rb').read())
    assert raw[:8] == MAGIC
    p = 8
    o_hash, o_size = raw[p:p+32], struct.unpack_from('<Q', raw, p+32)[0]; p += 40
    d_hash, d_size = raw[p:p+32], struct.unpack_from('<Q', raw, p+32)[0]; p += 40
    n = struct.unpack_from('<I', raw, p)[0]; p += 4
    assert len(src) == o_size and sha(src) == o_hash, '原版校验失败'
    out = bytearray(src)
    for _ in range(n):
        lba = struct.unpack_from('<I', raw, p)[0]; p += 4
        out[lba*SEC:lba*SEC+SEC] = raw[p:p+SEC]; p += SEC
    out = bytes(out)
    assert len(out) == d_size and sha(out) == d_hash, '成品校验失败'
    print('✓ 验证通过：%d 个扇区，应用后与原成品逐字节一致（SHA256 %s）' % (n, d_hash.hex()[:16]))
    return 0


def main():
    if len(sys.argv) < 4:
        print(__doc__); return 1
    mode = sys.argv[1]
    if mode == '生成':
        make(sys.argv[2], sys.argv[3], sys.argv[4])
        # 自动闭环验证
        verify(sys.argv[2], os.path.join(sys.argv[4], PATCH_NAME))
    elif mode == '验证':
        verify(sys.argv[2], sys.argv[3])
    else:
        print(__doc__); return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
