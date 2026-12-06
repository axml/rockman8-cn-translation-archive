# -*- coding: utf-8 -*-
"""
101_模拟器常驻.py —— 后台常驻启动 DuckStation 并保活，供 100 号 GDB 客户端连接。
父进程保持存活，避免 GUI 子进程被会话清理掉。

用法：
  python 101_模拟器常驻.py [cue路径] [-statefile 存档路径]
不带参数时使用「原汁原文版1」成品 cue。
"""
import os
import subprocess
import sys
import time

DS_DIR = r'D:\Emulator\PS\DuckStation'
EXE = os.path.join(DS_DIR, 'duckstation-qt-x64-ReleaseLTCG.exe')
CUE = (r'C:\Users\axmls\WorkBuddy\汉化\03_洛克人8'
       r'\成品_原汁原文版1\Rockman 8 (CN).cue')


def main():
    args = sys.argv[1:]
    cue = args[0] if args else CUE
    cmd = [EXE, '-nofullscreen']
    if '-statefile' in args:
        i = args.index('-statefile')
        cmd += ['-statefile', args[i + 1]]
    cmd.append(cue)
    print('启动:', cmd, flush=True)
    p = subprocess.Popen(cmd, cwd=DS_DIR)
    print('PID =', p.pid, flush=True)
    # 保活：父进程常驻，子进程独立运行
    while True:
        if p.poll() is not None:
            print('模拟器已退出，code =', p.returncode, flush=True)
            return
        time.sleep(1.0)


if __name__ == '__main__':
    main()
