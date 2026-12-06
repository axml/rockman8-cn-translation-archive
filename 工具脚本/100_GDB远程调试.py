# -*- coding: utf-8 -*-
"""
100_GDB远程调试.py —— DuckStation 内置 GDB RSP 服务器的轻量客户端。

用途：对《洛克人8》PS1 日版做动态逆向。
  - 连接 127.0.0.1:2345（settings.ini [Debug] EnableGDBServer=true）
  - 读/写仿真内存、读寄存器
  - 下执行/写/读/访问断点（Z0/Z2/Z3/Z4）
  - continue / step / 中断
  - 批处理命令文件（每行一条），或交互式 REPL

用法：
  python 100_GDB远程调试.py 探测
  python 100_GDB远程调试.py 命令 _dbg/gdb_cmd.txt
  python 100_GDB远程调试.py 交互

命令语法（见 dispatch()）：
  read  <hexVA> <len>          读内存（hex dump）
  write <hexVA> <hexbytes>     写内存
  regs                         读寄存器
  bp    <type> <hexVA> [size]  下断点；type=exec/write/read/access
  rm    <type> <hexVA> [size]  删断点
  cont  [timeout秒]           继续运行直到停止（超时自动中断）
  step                         单步
  raw   <任意RSP串>            直接发原始命令
  wait  <秒>                   等待
"""
import os
import re
import socket
import struct
import subprocess
import sys
import time

HOST, PORT = '127.0.0.1', 2345
DS_DIR = r'D:\Emulator\PS\DuckStation'
EXE = os.path.join(DS_DIR, 'duckstation-qt-x64-ReleaseLTCG.exe')
CUE = (r'C:\Users\axmls\WorkBuddy\汉化\03_洛克人8'
       r'\成品_原汁原文版1\Rockman 8 (CN).cue')

# MIPS R3000A GDB 寄存器顺序（DuckStation stub 采用标准 32 GPR + 若干 COP0）
REG_NAMES = ['zero', 'at', 'v0', 'v1', 'a0', 'a1', 'a2', 'a3',
             't0', 't1', 't2', 't3', 't4', 't5', 't6', 't7',
             's0', 's1', 's2', 's3', 's4', 's5', 's6', 's7',
             't8', 't9', 'k0', 'k1', 'gp', 'sp', 'fp', 'ra']
BP_TYPE = {'exec': 0, 'write': 2, 'read': 3, 'access': 4}


def csum(payload: bytes) -> str:
    return '%02x' % (sum(payload) & 0xFF)


class RSP:
    def __init__(self, host=HOST, port=PORT, timeout=6.0, verbose=False):
        self.s = socket.create_connection((host, port), timeout=timeout)
        self.s.settimeout(timeout)
        self.verbose = verbose
        self._buf = b''
        self.noack = False

    def _get(self, timeout=None):
        if self._buf:
            c, self._buf = self._buf[:1], self._buf[1:]
            return c
        if timeout is not None:
            self.s.settimeout(timeout)
        try:
            d = self.s.recv(1)
        except socket.timeout:
            return b''
        if not d:
            return b''
        return d

    def _packet(self, timeout=None):
        """读一个 RSP 包，返回 payload(bytes)；超时返回 None。跳过 ACK/噪声。"""
        deadline = time.time() + (timeout or 6.0)
        while time.time() < deadline:
            c = self._get()
            if c == b'$':
                break
            if c == b'':
                continue
        else:
            return None
        payload = b''
        while True:
            c = self._get()
            if c in (b'#', b''):
                break
            payload += c
        if c == b'':
            return None
        h1, h2 = self._get(), self._get()
        if not self.noack and h1 and h2:
            try:
                self.s.sendall(b'+')
            except OSError:
                pass
        if self.verbose:
            print('    <-- $%s#%s%s' % (payload.decode('latin1', 'replace'),
                                        h1.decode('latin1', 'replace'),
                                        h2.decode('latin1', 'replace')), flush=True)
        return payload

    def send(self, payload: bytes, want_reply=True, timeout=None):
        if isinstance(payload, str):
            payload = payload.encode('latin1')
        pkt = b'$' + payload + b'#' + csum(payload).encode()
        if self.verbose:
            print('    --> %s' % pkt.decode('latin1', 'replace'), flush=True)
        self.s.sendall(pkt)
        # 吞掉对方的 ACK
        if not self.noack:
            c = self._get()
            if c not in (b'+', b'-'):
                self._buf = c + self._buf
        if not want_reply:
            return None
        return self._packet(timeout)

    def no_ack_mode(self):
        r = self.send(b'qSupported:multiprocess-;xmlRegisters=mips')
        r2 = self.send(b'QStartNoAckMode')
        if r2 and r2.startswith(b'OK'):
            self.noack = True
        return r, r2

    # ---------- 高层 ----------
    def read_mem(self, addr, size):
        r = self.send(b'm%x,%x' % (addr, size))
        if r is None or r.startswith(b'E'):
            raise RuntimeError('读内存失败 @%#x: %r' % (addr, r))
        return bytes.fromhex(r.decode('latin1'))

    def write_mem(self, addr, data):
        hx = data.hex().encode()
        r = self.send(b'M%x,%x:%s' % (addr, len(data), hx))
        return r

    def regs(self):
        """返回 {名字: 值}。GDB 串里 'xx' 表示不可读寄存器，逐段跳过。"""
        r = self.send(b'g')
        if not r or r.startswith(b'E'):
            return {}
        hx = r.decode('latin1')
        out = {}
        for i, n in enumerate(REG_NAMES):
            seg = hx[i * 8:(i + 1) * 8]
            if len(seg) == 8 and 'x' not in seg.lower():
                out[n] = struct.unpack('<I', bytes.fromhex(seg))[0]
        # 32 GPR 之后是 32 位 COP0/特殊寄存器；名字先按编号占位，
        # 真实编号由 qXfer:features:read:target.xml 给出。
        i = 32
        while (i + 1) * 8 <= len(hx):
            seg = hx[i * 8:(i + 1) * 8]
            if len(seg) == 8 and 'x' not in seg.lower():
                out['r%d' % i] = struct.unpack('<I', bytes.fromhex(seg))[0]
            i += 1
        return out

    def features(self):
        r = self.send(b'qXfer:features:read:target.xml:0,fff')
        return r.decode('latin1', 'replace') if r else ''

    def bp(self, typ, addr, size=4):
        z = BP_TYPE[typ] if isinstance(typ, str) else typ
        return self.send(b'Z%d,%x,%x' % (z, addr, size))

    def rm(self, typ, addr, size=4):
        z = BP_TYPE[typ] if isinstance(typ, str) else typ
        return self.send(b'z%d,%x,%x' % (z, addr, size))

    def cont(self, timeout=10.0):
        self.s.settimeout(0.3)
        r = self.send(b'c', want_reply=False)
        # 等待停止包；超时发中断
        deadline = time.time() + timeout
        while time.time() < deadline:
            p = self._packet(timeout=0.4)
            if p is not None and (p.startswith(b'T') or p.startswith(b'S') or p.startswith(b'W')):
                return p
        try:
            self.s.sendall(b'\x03')
        except OSError:
            pass
        p = self._packet(timeout=2.0)
        return p

    def step(self):
        return self.send(b's')

    def interrupt(self):
        self.s.sendall(b'\x03')
        return self._packet(timeout=3.0)

    def raw(self, cmd, timeout=None):
        return self.send(cmd.encode('latin1'), timeout=timeout)


def stop_info(p):
    if p is None:
        return '超时/无停止包'
    s = p.decode('latin1', 'replace')
    pc = None
    m = re.search(r'(?:^|;)0*([0-9a-fA-F]{8})(?:;|$)', s)
    # 标准 T 包线程/寄存器字段里找 PC (reg 34 = hex 22)
    m2 = re.search(r'22:([0-9a-fA-F]{8})', s)
    if m2:
        pc = int(bytes.fromhex(m2.group(1))[::-1].hex(), 16)  # 小端
    return '%s%s' % (s[:160], ('  PC=%#010x' % pc) if pc else '')


def hexdump(data, base=0, width=16):
    lines = []
    for i in range(0, len(data), width):
        chunk = data[i:i + width]
        lines.append('%08x  %-47s  %s' % (
            base + i, ' '.join('%02x' % b for b in chunk),
            ''.join(chr(b) if 32 <= b < 127 else '.' for b in chunk)))
    return '\n'.join(lines)


def probe():
    print('== 1. 连接 %s:%d ==' % (HOST, PORT), flush=True)
    g = RSP(verbose=True)
    print('  已连接', flush=True)
    print('== 2. 初始停止包 ==', flush=True)
    p = g._packet(timeout=2.0)
    print('  ', stop_info(p), flush=True)
    print('== 3. qSupported ==', flush=True)
    print('  ', g.send(b'qSupported'), flush=True)
    print('== 4. ? ==', flush=True)
    print('  ', g.send(b'?'), flush=True)
    print('== 5. 读 exe 头 0x800C0000（应为 PS-X EXE） ==', flush=True)
    try:
        d = g.read_mem(0x800C0000, 16)
        print('  ', d, flush=True)
    except Exception as e:
        print('  失败:', e, flush=True)
    print('== 6. 读 kseg1 同一地址 ==', flush=True)
    try:
        d = g.read_mem(0xA00C0000, 16)
        print('  ', d, flush=True)
    except Exception as e:
        print('  失败:', e, flush=True)
    print('== 7. 寄存器 ==', flush=True)
    try:
        r = g.regs()
        print('  PC=%#010x ra=%#010x sp=%#010x v0=%#010x a0=%#010x' % (
            r.get('pc', 0), r.get('ra', 0), r.get('sp', 0),
            r.get('v0', 0), r.get('a0', 0)), flush=True)
        print('  共 %d 个' % len(r), flush=True)
    except Exception as e:
        print('  失败:', e, flush=True)
    print('== 8. 测试写断点 Z2 @0x801622d0 ==', flush=True)
    print('  ', g.bp('write', 0x801622d0, 4), flush=True)
    print('== 9. continue 3 秒 ==', flush=True)
    print('  ', stop_info(g.cont(3.0)), flush=True)
    try:
        r = g.regs()
        print('  停止时 PC=%#010x ra=%#010x' % (r.get('pc', 0), r.get('ra', 0)), flush=True)
    except Exception as e:
        print('  regs 失败', e, flush=True)
    print('== 10. 删除断点 ==', flush=True)
    print('  ', g.rm('write', 0x801622d0, 4), flush=True)
    g.s.close()
    print('探测结束', flush=True)


def dispatch(g, line):
    line = line.strip()
    if not line or line.startswith('#'):
        return
    parts = line.split()
    cmd = parts[0].lower()
    try:
        if cmd == 'read':
            a, n = int(parts[1], 16), int(parts[2], 0)
            print(hexdump(g.read_mem(a, n), a))
        elif cmd == 'write':
            a, hx = int(parts[1], 16), parts[2]
            print('write ->', g.write_mem(a, bytes.fromhex(hx)))
        elif cmd == 'regs':
            r = g.regs()
            print('  '.join('%s=%#010x' % (k, v) for k, v in r.items()))
        elif cmd == 'bp':
            print('bp ->', g.bp(parts[1], int(parts[2], 16),
                               int(parts[3], 0) if len(parts) > 3 else 4))
        elif cmd == 'rm':
            print('rm ->', g.rm(parts[1], int(parts[2], 16),
                               int(parts[3], 0) if len(parts) > 3 else 4))
        elif cmd == 'cont':
            t = float(parts[1]) if len(parts) > 1 else 10.0
            p = g.cont(t)
            print('stop:', stop_info(p))
            r = g.regs()
            print('  PC=%#010x ra=%#010x sp=%#010x v0=%#010x a0=%#010x a1=%#010x' % (
                r.get('pc', 0), r.get('ra', 0), r.get('sp', 0),
                r.get('v0', 0), r.get('a0', 0), r.get('a1', 0)))
        elif cmd == 'step':
            p = g.step()
            print('step:', stop_info(p))
        elif cmd == 'wait':
            time.sleep(float(parts[1]))
        elif cmd == 'raw':
            print('raw ->', g.raw(' '.join(parts[1:])))
        elif cmd == 'hex':
            a, n = int(parts[1], 16), int(parts[2], 0)
            print(g.read_mem(a, n).hex(' '))
        else:
            print('未知命令:', line)
    except Exception as e:
        print('!! %s -> %s: %s' % (line, type(e).__name__, e))


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else '探测'
    if mode == '启动':
        args = [EXE, '-nofullscreen', CUE]
        if len(sys.argv) > 2:
            args.insert(2, '-statefile')
            args.insert(3, sys.argv[2])
        print('启动:', args, flush=True)
        subprocess.Popen(args, cwd=DS_DIR)
        return
    if mode == '探测':
        probe()
        return
    g = RSP(verbose=False)
    p = g._packet(timeout=2.0)   # 吞初始 stop
    print('初始:', stop_info(p))
    if mode == '命令':
        for line in open(sys.argv[2], encoding='utf-8'):
            print('>>', line.strip(), flush=True)
            dispatch(g, line)
    elif mode == '交互':
        while True:
            try:
                dispatch(g, input('gdb> '))
            except (EOFError, KeyboardInterrupt):
                break
    g.s.close()


if __name__ == '__main__':
    main()
