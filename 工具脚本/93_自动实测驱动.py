"""93_自动实测驱动.py —— 无需用户协助，由 AI 自己驱动 DuckStation 完成实机验证。

用法（后台常驻）：
    python 99_公共/工具/93_自动实测驱动.py <cue路径>

启动后循环读取命令文件 03_洛克人8/_dbg/ds_cmd.txt，执行完一轮把结果
写入 ds_status.txt 并清空命令文件。命令（每行一条）：
    K K L ENTER     依次按键（Cross=K / Circle=L / 方向=UP DOWN LEFT RIGHT）
    WAIT 3          等待秒数
    SAVE <标签>     按 F2 保存即时存档，复制到 _dbg/saves/<标签>.sav
    SHOT            桌面截屏 → _dbg/ds_screen.png
    GSHOT           按 F10 让模拟器导出原尺寸游戏截图 → _dbg/ds_game.png
    FOCUS           打印当前窗口与前台状态
    QUIT            关闭模拟器并退出

★ 洛克人8 日版：确定 = ○ = Circle = L；取消 = × = Cross = K。
★ 不要用 -fastboot（实测会卡在黑屏）；-statefile 对中文/正斜杠路径会失败。
★ 每次启动先把 savestates 目录备份到 _dbg/saves/baseline_<时间戳>/，
  避免 F2 覆盖用户原有的即时存档槽位。

依赖：Pillow（截屏）、ctypes（Win32 输入）。无需额外安装包。
"""
import ctypes
import os
import shutil
import subprocess
import sys
import time
from ctypes import wintypes
from datetime import datetime

DS_DIR = r'D:\Emulator\PS\DuckStation'
EXE = os.path.join(DS_DIR, 'duckstation-qt-x64-ReleaseLTCG.exe')
SAVES_DIR = os.path.join(DS_DIR, 'savestates')
SHOTS_DIR = os.path.join(DS_DIR, 'screenshots')
DBG = r'C:\Users\axmls\WorkBuddy\汉化\03_洛克人8\_dbg'
CMD = os.path.join(DBG, 'ds_cmd.txt')
STATUS = os.path.join(DBG, 'ds_status.txt')
SCREEN = os.path.join(DBG, 'ds_screen.png')
GAME_SCREEN = os.path.join(DBG, 'ds_game.png')
OUT_SAVES = os.path.join(DBG, 'saves')

VK = {
    'K': 0x4B, 'L': 0x4C, 'J': 0x4A, 'I': 0x49,
    'ENTER': 0x0D, 'SPACE': 0x20, 'ESC': 0x1B,
    'UP': 0x26, 'DOWN': 0x28, 'LEFT': 0x25, 'RIGHT': 0x27,
    'F1': 0x70, 'F2': 0x71, 'F3': 0x72, 'F4': 0x73,
    'F10': 0x79, 'F11': 0x7A, 'F': 0x46, 'R': 0x52,
}

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
WM_KEYDOWN, WM_KEYUP = 0x0100, 0x0101


def windows():
    out = []
    GetWindowText = user32.GetWindowTextW
    GetWindowTextLength = user32.GetWindowTextLengthW

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = GetWindowTextLength(hwnd)
            if n:
                b = ctypes.create_unicode_buffer(n + 1)
                GetWindowText(hwnd, b, n + 1)
                out.append((hwnd, b.value))
        return True

    user32.EnumWindows(cb, 0)
    return out


def focus():
    """强制模拟器窗口成为前台；返回 (hwnd, 标题, 是否成功)。"""
    target = None
    for hwnd, title in windows():
        t = title.lower()
        if ('duckstation' in t or 'rockman' in t or '洛克人' in title
                or 'ロックマン' in title or 'メタル' in title):
            target = (hwnd, title)
            break
    if target is None:
        return (None, 'no-window', False)
    hwnd, title = target
    try:
        # ALT 轻按：Windows 允许「刚收到输入」的进程抢焦点
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        fg = user32.GetForegroundWindow()
        tid_fg = user32.GetWindowThreadProcessId(fg, None)
        tid_me = kernel32.GetCurrentThreadId()
        attached = False
        if tid_fg and tid_fg != tid_me:
            attached = bool(user32.AttachThreadInput(tid_me, tid_fg, True))
        user32.ShowWindow(hwnd, 9)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.SetActiveWindow(hwnd)
        if attached:
            user32.AttachThreadInput(tid_me, tid_fg, False)
    except Exception:
        pass
    time.sleep(0.15)
    return (hwnd, title, user32.GetForegroundWindow() == hwnd)


def key(name, hold=0.09):
    vk = VK.get(name.upper())
    if vk is None:
        return '未知按键 %s' % name
    scan = user32.MapVirtualKeyW(vk, 0)       # ★ 必须带扫描码，否则 SDL 收不到
    hwnd, _t, ok = focus()
    if ok or hwnd is None:
        user32.keybd_event(vk, scan, 0, 0)
        time.sleep(hold)
        user32.keybd_event(vk, scan, 2, 0)
    else:
        lp = 1 | (scan << 16)
        user32.PostMessageW(hwnd, WM_KEYDOWN, vk, lp)
        time.sleep(hold)
        user32.PostMessageW(hwnd, WM_KEYUP, vk, lp | (0xC0 << 24))
    time.sleep(0.05)
    return ''


def snapshot():
    return {f: (os.path.getsize(os.path.join(SAVES_DIR, f)),
                os.stat(os.path.join(SAVES_DIR, f)).st_mtime_ns)
            for f in os.listdir(SAVES_DIR) if f.lower().endswith('.sav')}


def save(tag):
    """F2 保存；偶发不生效时重试一次。返回新增/变化的文件。"""
    os.makedirs(OUT_SAVES, exist_ok=True)
    for attempt in range(3):
        before = snapshot()
        key('F2')
        time.sleep(1.5)
        changed = [f for f in snapshot()
                   if f not in before or snapshot()[f] != before[f]]
        if changed:
            newest = max(changed,
                         key=lambda f: os.stat(os.path.join(SAVES_DIR, f)).st_mtime_ns)
            src = os.path.join(SAVES_DIR, newest)
            dst = os.path.join(OUT_SAVES, tag + '.sav')
            shutil.copy2(src, dst)
            return 'SAVE %s ← %s (%d B)' % (dst, newest, os.path.getsize(dst))
    return 'SAVE 失败：F2 重试 3 次未生成新存档'


def shot():
    try:
        from PIL import ImageGrab
        ImageGrab.grab().save(SCREEN)
        return '截屏 %s' % SCREEN
    except Exception as e:
        return '截屏失败 %s' % e


def gshot():
    before = {f for f in os.listdir(SHOTS_DIR) if f.lower().endswith('.png')}
    key('F10')
    time.sleep(1.5)
    new = [f for f in os.listdir(SHOTS_DIR)
           if f.lower().endswith('.png') and f not in before]
    if not new:
        return 'GSHOT 失败：未生成游戏截图'
    src = os.path.join(SHOTS_DIR, max(new, key=lambda f: os.path.getmtime(
        os.path.join(SHOTS_DIR, f))))
    shutil.copy2(src, GAME_SCREEN)
    return 'GSHOT %s ← %s' % (GAME_SCREEN, os.path.basename(src))


def main():
    cue = sys.argv[1]
    assert os.path.isfile(EXE), '找不到 DuckStation 主程序'
    assert os.path.isfile(cue), '找不到 cue: %s' % cue

    # ★ 先备份用户原有的即时存档，F2 会覆盖槽位文件
    os.makedirs(OUT_SAVES, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    base = os.path.join(OUT_SAVES, 'baseline_' + stamp)
    shutil.copytree(SAVES_DIR, base, dirs_exist_ok=True)
    print('已备份即时存档 →', base, flush=True)

    args = [EXE, '-nofullscreen', cue]     # ★ 不要 -fastboot
    print('启动参数:', args, flush=True)
    p = subprocess.Popen(args, cwd=DS_DIR)
    print('pid=%d' % p.pid, flush=True)
    open(CMD, 'w', encoding='utf-8').write('')
    time.sleep(8)
    print('窗口:', focus(), flush=True)
    print(shot(), flush=True)

    alive, idle = True, 0
    try:
        while alive:
            time.sleep(0.4)
            if p.poll() is not None:
                print('模拟器已自行退出', flush=True)
                break
            if not os.path.isfile(CMD):
                continue
            txt = open(CMD, 'r', encoding='utf-8', errors='replace').read().strip()
            if not txt:
                idle += 1
                if idle > 1500:            # 约 10 分钟无命令自动收工
                    print('空闲超时，自动退出', flush=True)
                    break
                continue
            idle = 0
            open(CMD, 'w', encoding='utf-8').write('')
            log = []
            for line in txt.splitlines():
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                parts = line.split()
                op = parts[0].upper()
                if op == 'QUIT':
                    alive = False
                    log.append('QUIT')
                    break
                elif op == 'WAIT':
                    t = float(parts[1]) if len(parts) > 1 else 1
                    time.sleep(t)
                    log.append('WAIT %.1fs' % t)
                elif op == 'SHOT':
                    log.append(shot())
                elif op == 'GSHOT':
                    focus()
                    log.append(gshot())
                elif op == 'SAVE':
                    log.append(save(parts[1] if len(parts) > 1 else 'snap'))
                elif op == 'FOCUS':
                    log.append('FOCUS %s' % (focus(),))
                else:
                    for k in parts:
                        e = key(k)
                        if e:
                            log.append(e)
                    log.append('KEYS ' + ' '.join(parts))
            focus()
            log.append(shot())
            open(STATUS, 'w', encoding='utf-8').write('\n'.join(log))
            print('---', ' | '.join(log), flush=True)
    finally:
        if p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=5)
            except Exception:
                p.kill()
        print('已关闭模拟器', flush=True)


if __name__ == '__main__':
    main()
