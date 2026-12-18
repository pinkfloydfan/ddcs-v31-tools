#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only decoder for DDCS V3.1 `setting` + `uservar`, labelled from `eng`.
usage: decode_settings.py BACKUP_DIR"""
import re,struct,sys,pathlib
b=pathlib.Path(sys.argv[1])
s=(b/'setting').read_bytes(); u=(b/'uservar').read_bytes()
assert len(s)==170000 and len(u)==2000,'unexpected file size'
val={i:struct.unpack_from('<f',s,i*340)[0] for i in range(500)}
val|={2000+i:struct.unpack_from('<f',u,i*4)[0] for i in range(500)}
for line in (b/'eng').read_bytes().decode('gb18030','replace').splitlines():
    m=re.match(r'#(\d+)(=\S+)?\s+-t(\d)',line)
    if not m: continue
    n=int(m[1]); name=re.search(r'-s1\s*"([^"]*)"',line); unit=re.search(r'-s2"([^"]*)"',line)
    v=val[n]; opt=re.search(r'-i%d"([^"]*)"'%int(v),line) if v==v and abs(v)<99 and v>=0 else None
    lo=re.search(r'-min=([-\d.]+)',line); hi=re.search(r'-max=([-\d.]+)',line)
    bad=lo and hi and not float(lo[1])<=v<=float(hi[1])
    print(f"#{n:<5}{v:>12.4f} {unit[1] if unit else '':9}{name[1] if name else '?'}{'  => '+opt[1] if opt else ''}{'  [OUT OF RANGE]' if bad else ''}")
