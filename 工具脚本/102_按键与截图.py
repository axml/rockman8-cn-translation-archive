# -*- coding: utf-8 -*-
"""
102_按键与截图.py —— 给 DuckStation 窗口发按键 / 截游戏画面（独立、无依赖）。

用法：
  python 102_按键与截图.py 键 F1 [等待秒]
  python 102_按键与截图.py 键 L L L DOWN RIGHT    # 多键依次
  python 102_按键与截图.py 截图 输出路径.png
"""
import ctypes
import ctypes.wintypes as wintypes
import os
import sys
import time

user32 = ctypes.WinDLL('user32', use_last_error=True)
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)

VK = {
    'F1': 0x70, 'F2': 0x71, 'F3': 0x72, 'F4': 0x73, 'F5': 0x74,
    'F10': 0x79, 'ENTER': 0x0D, 'ESC': 0x1B, 'SPACE': 0x20,
    'UP': 0x26, 'DOWN': 0x28, 'LEFT': 0x25, 'RIGHT': 0x27,
    'L': 0x4C, 'K': 0x4B, 'F': 0x46, 'X': 0x58, 'Z': 0x5A,
    'A': 0x41, 'S': 0x53, 'D': 0x44, 'W': 0x57,
}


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
        user32.keybd_event(0x12, 0, 0, 0)     # ALT 轻按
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
    scan = user32.MapVirtualKeyW(vk, 0)
    # 方向键必须带 KEYEVENTF_EXTENDEDKEY，否则 DuckStation 收不到十字键，
    # 表现为「按 DOWN 光标不动」。普通按键 ext=0，行为不变。
    ext = 0x0001 if name.upper() in ('UP', 'DOWN', 'LEFT', 'RIGHT') else 0
    hwnd, _t, ok = focus()
    if ok or hwnd is None:
        user32.keybd_event(vk, scan, ext, 0)
        time.sleep(hold)
        user32.keybd_event(vk, scan, 2 | ext, 0)
    else:
        lp = 1 | (scan << 16)
        user32.PostMessageW(hwnd, 0x0100, vk, lp)   # WM_KEYDOWN
        time.sleep(hold)
        user32.PostMessageW(hwnd, 0x0101, vk, lp | 0xC0000000)
    return '%s ok=%s' % (name, ok)


def shot(path):
    """PrintWindow 截取窗口客户区；需要 Pillow。"""
    from PIL import Image
    import win32gui  # 可能没有，用 ctypes 代替
    return None


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    mode = sys.argv[1]
    if mode == '键':
        for k in sys.argv[2:]:
            if k.replace('.', '', 1).isdigit():
                time.sleep(float(k))
            else:
                print(k, '->', key(k), flush=True)
                time.sleep(0.18)
    elif mode == '窗口':
        for h, t in windows():
            if t.strip():
                print(h, t)
    else:
        print('未知模式', mode)


if __name__ == '__main__':
    main()
