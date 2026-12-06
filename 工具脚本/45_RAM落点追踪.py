# -*- coding: utf-8 -*-
"""45_RAM落点追踪.py — 用 savestate 的 RAM 追踪 COMNCHAR.PAC 子文件落点 + exe 镜像定位
为阶段2扩容(路线B2)找: ①子文件0x100/0x101的RAM地址 ②类型5处理器代码 ③DMA上传函数"""
import struct, sys, os
import zstandard as zstd
import importlib.util as u

SAV = sys.argv[1] if len(sys.argv) > 1 else '03_洛克人8/人工数据/7.sav'
DBG = '03_洛克人8/_dbg'
NEW = '03_洛克人8/成品_试验0v7/Rockman 8 (CN) (Track 1).bin'

# ---- savestate → RAM ----
d = open(SAV, 'rb').read()
pos = d.find(b'\x28\xb5\x2f\xfd', 0x100)
dctx = zstd.ZstdDecompressor()
rest = d[pos:]
obj = dctx.decompressobj()
obj.decompress(rest[:8 * 1024 * 1024])
obj2 = dctx.decompressobj()
blob = obj2.decompress(obj.unused_data[:32 * 1024 * 1024])
ram = blob[:0x200000]
open(os.path.join(DBG, 'ram_7sav.bin'), 'wb').write(ram)
print('RAM 导出 %dKB -> _dbg/ram_7sav.bin' % (len(ram) // 1024))

# ---- COMNCHAR.PAC 文件 ----
s1 = u.spec_from_file_location('sc', '99_公共/工具/35_文本区全盘扫描.py')
sc = u.module_from_spec(s1); s1.loader.exec_module(sc)
files = {n: (lba, sz) for n, lba, sz in sc.list_files()}
SEC, USER = 2352, 24
lba, sz = files['STDATA/COMNCHAR.PAC']
f = open(NEW, 'rb'); buf = bytearray()
for i in range((sz + 2047) // 2048):
    f.seek((lba + i) * SEC + USER); buf += f.read(2048)
f.close()
pac = bytes(buf[:sz])
print('COMNCHAR.PAC %d 字节' % sz)

def ram_find(needle, lo=0, hi=0x200000, limit=8):
    hits = []
    start = lo
    while len(hits) < limit:
        i = ram.find(needle, start, hi)
        if i < 0:
            break
        hits.append(i)
        start = i + 1
    return hits

def va(a):
    return '0x%08x' % (a + 0x80000000)

# ---- 各子文件指纹搜索 ----
# PAC 结构: 先看头 0x40 字节
print('\nPAC 头 0x40:', pac[:0x40].hex())
# 子文件边界已知: 0x100/0x101 各 0x18000, 0x2a000 小字库, 0x2b000 字库主页, 0x33000 UI
probes = [
    ('子文件@0x100 (0x18000B)', 0x100 + 0x800, 64),   # 跳过头取中部指纹
    ('子文件@0x18100 (0x18000B)', 0x18100 + 0x800, 64),
    ('半宽小字库@0x2a000', 0x2a000, 64),
    ('字库主页@0x2b000', 0x2b000, 64),
    ('UI纹理@0x33000', 0x33000 + 0x800, 64),
]
for tag, off, n in probes:
    fp = pac[off:off + n]
    if not any(fp):
        print('%s: 指纹全零, 换偏移' % tag)
        continue
    hits = ram_find(fp)
    print('%s 指纹@%#x → RAM %s' % (tag, off, [va(h) for h in hits] if hits else '未找到'))

# ---- exe 镜像定位: 主程序载入 0x800c0000, 文件偏移=VA-0x800BC000 ----
# 取 exe 内已知代码指纹: 解析器 0x80103c04 → 文件偏移 0x47c04
exe = open('03_洛克人8/_dbg/mm8/SLPS_006.30', 'rb').read()
print('\nexe 大小 %d 字节' % len(exe))
fp = exe[0x47c04:0x47c04 + 64]
hits = ram_find(fp)
print('解析器(0x80103c04)指纹 → RAM %s (期望 0x80103c04-0x80000000=0x103c04)' % [va(h) for h in hits])
fp2 = exe[0x47c04 - 0x8000:0x47c04 - 0x8000 + 64] if len(exe) > 0x50000 else b''
# exe 全镜像粗定位: 头部
hits2 = ram_find(exe[0x800:0x840])
print('exe 头部指纹 → RAM %s' % [va(h) for h in hits2])
