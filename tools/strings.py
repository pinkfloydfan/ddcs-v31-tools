"""Print printable strings (ASCII + GBK) with file offsets. usage: strings.py FILE [minlen]"""
# SPDX-License-Identifier: GPL-3.0-or-later
import re,sys
d=open(sys.argv[1],'rb').read(); n=int(sys.argv[2]) if len(sys.argv)>2 else 5
for m in re.finditer(rb'(?:[\x20-\x7e\t\r\n]|[\x81-\xfe][\x40-\xfe]){%d,}'%n,d):
    print(f"{m.start():#x}\t{m.group().decode('gb18030','replace')!r}")
