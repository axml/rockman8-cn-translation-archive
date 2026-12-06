# -*- coding: utf-8 -*-
"""
汉化工具箱 · 图形化菜单（给人用的入口）
双击工作区根目录的「启动工具箱.bat」就会进到这里。
"""

import os
import sys
import glob
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 工作区根（99_公共/工具 的上两级）
TOOLDIR = os.path.dirname(os.path.abspath(__file__))


def run(script, args):
    cmd = [sys.executable, os.path.join(TOOLDIR, script)] + args
    print()
    print('> ' + ' '.join(cmd))
    print('-' * 60)
    try:
        subprocess.call(cmd)
    except KeyboardInterrupt:
        pass
    print('-' * 60)


def pick_file(subdir, label, exts=None):
    d = os.path.join(ROOT, subdir)
    if not os.path.isdir(d):
        return None
    files = sorted(f for f in os.listdir(d)
                   if os.path.isfile(os.path.join(d, f))
                   and (exts is None or os.path.splitext(f)[1].lower() in exts))
    if not files:
        print('  「%s」里还没有文件。' % subdir)
        return None
    print(label)
    for i, f in enumerate(files, 1):
        print('   [%d] %s' % (i, f))
    while True:
        s = input('  选编号（回车 = 1）：').strip()
        if not s:
            return os.path.join(d, files[0])
        if s.isdigit() and 1 <= int(s) <= len(files):
            return os.path.join(d, files[int(s) - 1])
        print('  无效输入，重选。')


def ask(prompt, default=''):
    s = input('%s%s' % (prompt, ('（回车 = %s）' % default) if default else '')).strip()
    return s or default


def rel(p):
    return os.path.relpath(p, ROOT)


MENU = """
============================================================
   汉化工具箱 · GBA / NDS
============================================================
  [0] 造练习样本        没有真 ROM？先用假数据跑通全流程
  [1] 生成编码表        造 .tbl，扫描文本的前置条件
  [2] 扫描文本          把 ROM 里的对白全揪出来
  [3] 译文长度检查      防止中文超长写崩游戏（必做）
  [4] 生成中文点阵字库  把译文变成游戏能显示的点阵
  [5] 写入文本          把中文真正塞进 ROM
  [6] 生成 / 应用补丁   做完之后发布给别人用的东西
  [7] 侦察 ROM          拿到新游戏先跑这个，判断好不好做
  [8] 生成对照表        把扫描结果变成能翻译的工作单（去重+算容量）
  [9] 侦察字库          找字库位置/格式，评估中文塞不塞得下
------------------------------------------------------------
   -- 以下四步是「真汉化」流水线（前九步摸清底细后走这条）--
  [10] 应用译文         把译文批次（编号,译文）合并回对照表
  [11] 生成汉字分配表   决定每个中文字用哪个编码槽（复用/新画）
  [12] 生成中文字模     把新字画成游戏格式点阵 + 出效果预览图
  [13] 回写中文         译文+字库写进 ROM，并自动回读校验
  [14] 查找改线性       游戏按名字二分查找会被汉化打乱顺序，改成线性
  [q] 退出
------------------------------------------------------------"""


def find_scan():
    d = os.path.join(ROOT, '01_装甲机器人GX/03_文本_原文译文')
    if not os.path.isdir(d):
        return None
    fs = sorted(f for f in os.listdir(d)
                if f.startswith('扫描结果_') and f.endswith('.csv'))
    return os.path.join(d, fs[-1]) if fs else None


def main():
    while True:
        print(MENU)
        c = input('  选一个：').strip().lower()

        if c == 'q':
            return
        elif c == '0':
            run('00_造练习样本.py', [])
        elif c == '1':
            codec = ask('  编码（shift_jis / gbk）', 'shift_jis')
            run('01_生成编码表.py', ['--codec', codec])
        elif c == '2':
            rom = pick_file('01_装甲机器人GX/00_原始ROM', '  选要扫描的 ROM：',
                            ('.gba', '.nds', '.bin', '.z64', '.v64', '.smc', '.sfc'))
            if not rom:
                continue
            tbl = ask('  编码表', rel(os.path.join(ROOT, '01_装甲机器人GX/02_编码表', 'shift_jis.tbl')))
            run('02_扫描文本.py', [rel(rom), '--tbl', tbl])
        elif c == '3':
            csvf = pick_file('01_装甲机器人GX/03_文本_原文译文', '  选对照表：', ('.csv',))
            if not csvf:
                continue
            run('03_译文长度检查.py', [rel(csvf)])
        elif c == '4':
            src = pick_file('01_装甲机器人GX/03_文本_原文译文', '  生字从哪来：', ('.csv', '.txt'))
            if not src:
                continue
            size = ask('  点阵边长（12 或 16）', '16')
            run('04_生成中文点阵字库.py',
                ['--chars', rel(src), '--size', size])
        elif c == '5':
            rom = pick_file('01_装甲机器人GX/00_原始ROM', '  选原版 ROM：',
                            ('.gba', '.nds', '.bin'))
            if not rom:
                continue
            csvf = pick_file('01_装甲机器人GX/03_文本_原文译文', '  选对照表：', ('.csv',))
            if not csvf:
                continue
            base = os.path.splitext(os.path.basename(rom))[0]
            out = ask('  输出文件名', '01_装甲机器人GX/01_解包工作区/%s_汉化版.gba' % base)
            run('06_写入文本.py', [rel(rom), rel(csvf), out])
        elif c == '6':
            mode = ask('  生成补丁 还是 应用补丁？（生成/应用）', '生成')
            rom = pick_file('01_装甲机器人GX/00_原始ROM', '  选原版 ROM：', ('.gba', '.nds', '.bin'))
            if not rom:
                continue
            if mode == '生成':
                mod = pick_file('01_装甲机器人GX/01_解包工作区', '  选汉化版 ROM：', ('.gba', '.nds', '.bin'))
                if not mod:
                    continue
                name = ask('  补丁文件名',
                           '01_装甲机器人GX/05_输出补丁/%s_汉化补丁.ips' % os.path.splitext(os.path.basename(rom))[0])
                run('05_生成补丁.py', ['生成', rel(rom), rel(mod), name])
            else:
                patch = pick_file('01_装甲机器人GX/05_输出补丁', '  选补丁：', ('.ips',))
                if not patch:
                    continue
                name = ask('  输出文件名', '01_装甲机器人GX/01_解包工作区/补丁验证.gba')
                run('05_生成补丁.py', ['应用', rel(rom), rel(patch), name])
        elif c == '7':
            rom = pick_file('01_装甲机器人GX/00_原始ROM', '  选要侦察的 ROM：',
                            ('.gba', '.nds', '.bin', '.z64', '.v64', '.smc', '.sfc'))
            if not rom:
                continue
            run('07_侦察ROM.py', [rel(rom)])
        elif c == '8':
            scan = find_scan()
            if not scan:
                print('  还没找到扫描结果，先跑一次 [2] 扫描文本。')
                input('  按回车回到菜单…')
                continue
            print('  用哪份扫描结果？')
            print('   [1] %s（最新）' % os.path.basename(scan))
            print('   [2] 自己挑一个')
            if ask('  选', '1') == '2':
                scan = pick_file('01_装甲机器人GX/03_文本_原文译文', '  选扫描结果：', ('.csv',))
                if not scan:
                    continue
            lo = ask('  只取某个区间？起始偏移（回车=全部）', '')
            args = [rel(scan)]
            if lo:
                args += ['--from', lo]
                hi = ask('  结束偏移', '')
                if hi:
                    args += ['--to', hi]
            run('08_生成对照表.py', args)
        elif c == '9':
            print('  字库侦察分三步，按顺序来：')
            print('   [1] scan   扫描 ROM，列出"长得像字库"的区域')
            print('   [2] table  导出游戏字符表（字形排列顺序的钥匙）')
            print('   [3] render 把某个偏移渲染成图，肉眼确认是不是字库')
            step = ask('  做哪步', 'scan')
            rom = pick_file('01_装甲机器人GX/00_原始ROM', '  选 ROM：',
                            ('.gba', '.nds', '.bin'))
            if not rom:
                continue
            if step == 'scan':
                run('09_侦察字库.py', ['scan', rel(rom)])
            elif step == 'table':
                off = ask('  字符表偏移', '0x0')
                run('09_侦察字库.py', ['table', rel(rom), '--offset', off])
            elif step == 'render':
                off = ask('  渲染起始偏移', '0x0')
                fmt = ask('  格式', '2bpp8x16')
                n = ask('  渲染几个字形', '128')
                out = ask('  输出文件', '01_装甲机器人GX/04_字库/字库候选.png')
                run('09_侦察字库.py',
                    ['render', rel(rom), '--offset', off, '--fmt', fmt,
                     '--tiles', n, '--out', out])
            else:
                print('  没这个步骤。')
        elif c == '10':
            print('  把「译文批次」下所有 译文_*.csv 合并回原文旁边。')
            d = ask('  批次目录', '01_装甲机器人GX/03_文本_原文译文/译文批次')
            run('10_应用译文.py', ['--dir', d])
        elif c == '11':
            rom = pick_file('01_装甲机器人GX/00_原始ROM', '  选原版 ROM：', ('.gba', '.nds', '.bin'))
            if not rom:
                continue
            src = pick_file('01_装甲机器人GX/03_文本_原文译文', '  选译文全量表：', ('.csv',))
            if not src:
                continue
            run('11_生成汉字分配表.py', ['--rom', rel(rom), '--src', rel(src)])
        elif c == '12':
            print('  用 Windows 黑体把「新增」的字画成游戏点阵。')
            print('  字体：C:/Windows/Fonts/simhei.ttf（想换用 --font 手动调）')
            run('12_生成中文字模.py', [])
        elif c == '13':
            rom = pick_file('01_装甲机器人GX/00_原始ROM', '  选原版 ROM：', ('.gba', '.nds', '.bin'))
            if not rom:
                continue
            src = pick_file('01_装甲机器人GX/03_文本_原文译文', '  选译文全量表：', ('.csv',))
            if not src:
                continue
            out = ask('  输出文件名', '01_装甲机器人GX/01_解包工作区/汉化版.gba')
            run('13_回写中文.py', ['--rom', rel(rom), '--src', rel(src), '--out', out])
        elif c == '14':
            rom = pick_file('01_装甲机器人GX/01_解包工作区', '  选要修的汉化版 ROM：', ('.gba', '.nds', '.bin'))
            if not rom:
                continue
            run('14_查找改线性.py', ['--rom', rel(rom)])
        else:
            print('  没这个选项。')
            continue

        input('\n  按回车回到菜单…')


if __name__ == '__main__':
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print('\n再见。')
