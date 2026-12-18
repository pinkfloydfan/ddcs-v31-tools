#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Find code referencing file offsets/strings in motion.out and disassemble around it.
usage: disasm.py ELF xref STRING... | disasm.py ELF at VADDR [COUNT] | disasm.py ELF callers VADDR"""
import sys,struct,pathlib
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/'.pydeps'))
from capstone import *
d=open(sys.argv[1],'rb').read(); B=0x8000; END=0xca000
def cstr(v):
    o=v-B
    if not 0xca000<=o<0xd4400: return None
    e=d.find(b'\0',o); 
    try: return d[o:e].decode('gb18030')
    except Exception: return None
md=Cs(CS_ARCH_ARM,CS_MODE_ARM)
def dis(v,n):
    o=v-B
    for i in range(n):
        ins=next(md.disasm(d[o+4*i:o+4*i+4],v+4*i),None)
        if not ins: print(f"{v+4*i:#x}: .word {struct.unpack_from('<I',d,o+4*i)[0]:#x}"); continue
        c=''
        if ins.mnemonic.startswith('ldr') and '[pc' in ins.op_str and ins.op_str.count(',')==2:
            imm=int(ins.op_str.split('#')[1].rstrip(']'),0); a=ins.address+8+imm; w=struct.unpack_from('<I',d,a-B)[0]; s=cstr(w); c=f" ; ={w:#x} {s!r}" if s else f" ; ={w:#x}"
        print(f"{ins.address:#x}: {ins.mnemonic} {ins.op_str}{c}")
cmd=sys.argv[2]
if cmd=='at': dis(int(sys.argv[3],0),int(sys.argv[4]) if len(sys.argv)>4 else 60)
if cmd=='callers':
    t=int(sys.argv[3],0)
    for o in range(0,END,4):
        w=struct.unpack_from('<I',d,o)[0]
        if (w>>24)&0xf in(0xa,0xb) and (w>>28)<15:
            im=w&0xffffff; im-= (im&0x800000)*2
            if o+B+8+im*4==t: print(hex(o+B),'bl' if (w>>24)&1 else 'b')
if cmd=='xref':
    for s in sys.argv[3:]:
        p=s.encode('gb18030'); o=d.find(p+b'\0')
        while o>=0:
            v=o+B; w=struct.pack('<I',v); q=d.find(w)
            while q>=0:
                if q<END:
                    users=[hex(a+B) for a in range(max(0,q-4104),min(END,q+4104),4) for x in [struct.unpack_from('<I',d,a)[0]] if (x&0x0f7f0000)==0x051f0000 and a+8+(x&0xfff)*(1 if x&0x800000 else -1)==q]
                    print(repr(s),hex(v),'lit',hex(q+B),'used',users)
                else: print(repr(s),hex(v),'data',hex(q))
                q=d.find(w,q+1)
            o=d.find(p+b'\0',o+1)
