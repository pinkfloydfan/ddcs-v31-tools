#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Convert a raw controller screen grab (480x272, RGB565 little-endian) to PNG.  fb2png.py IN.raw [OUT.png]"""
import struct, sys, zlib
W, H = 480, 272

def main():
    src = sys.argv[1]; dst = sys.argv[2] if len(sys.argv) > 2 else src.rsplit('.', 1)[0] + '.png'
    data = open(src, 'rb').read()
    if len(data) < W * H * 2: sys.exit(f'{src}: {len(data)} bytes, expected {W*H*2}')
    rows = bytearray()
    for y in range(H):
        rows.append(0)
        for (p,) in struct.iter_unpack('<H', data[y * W * 2:(y + 1) * W * 2]):
            r, g, b = p >> 11, (p >> 5) & 63, p & 31
            rows += bytes(((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)))
    chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(bytes(rows), 9)) + chunk(b'IEND', b'')
    open(dst, 'wb').write(png); print(dst)

if __name__ == '__main__': main()
