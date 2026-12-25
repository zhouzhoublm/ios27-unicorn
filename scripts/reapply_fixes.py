import sys,struct,capstone,subprocess,bisect
sys.path.insert(0,'/root/12s-ios/UniXNU/kits/XnuPrelink')
from kc_image import Image
from fileset_emit import decode
SRC=sys.argv[1]; OUT=sys.argv[2]
d=bytearray(open(SRC,'rb').read()); kc=Image(bytes(d))
base=0xfffffff007004000
def vf(va):
    for s in kc.segments:
        if s['va']<=va<s['va']+s['filesize']: return s['fileoff']+va-s['va']
def va_of(fo):
    for s in kc.segments:
        if s['fileoff']<=fo<s['fileoff']+s['filesize']: return s['va']+fo-s['fileoff']
nm=subprocess.run(['llvm-nm','-n',SRC],capture_output=True,text=True).stdout
names={}; sym=[]
for l in nm.split('\n'):
    p=l.split()
    if len(p)==3 and len(p[0])==16:
        try:
            a=int(p[0],16); names.setdefault(p[2],a); sym.append((a,p[2]))
        except: pass
sym.sort(); al=[x[0] for x in sym]
def func_end(a):
    i=bisect.bisect_right(al,a); return sym[i][0] if i<len(sym) else a+0x1000
md=capstone.Cs(capstone.CS_ARCH_ARM64,capstone.CS_MODE_ARM); md.skipdata=True
NOP=0xd503201f
def put(va,ins): struct.pack_into('<I',d,vf(va),ins)
log=[]
# 1) arm_vm_prot_finalize: NOP the last 'bl arm_vm_page_granular_prot' (kernel __DATA_CONST RNX)
a=names['_arm_vm_prot_finalize']; tgt=names['_arm_vm_page_granular_prot']; last=None
for x in md.disasm(bytes(d[vf(a):vf(func_end(a))]), a):
    if x.mnemonic=='bl' and x.op_str=='#%#x'%tgt: last=x.address
put(last,NOP); log.append(('prot_finalize RNX call',hex(last)))
# 2) amfi_interface_register: NOP the first cbnz (already-set panic)
a=names['_amfi_interface_register']
for x in md.disasm(bytes(d[vf(a):vf(a)+0x40]), a):
    if x.mnemonic=='cbnz': put(x.address,NOP); log.append(('amfi re-register',hex(x.address))); break
# 3) minimac_policy_init: NOP the first bl mac_policy_register (mini AMFI policy)
a=names['_minimac_policy_init']; tgt=names['_mac_policy_register']
for x in md.disasm(bytes(d[vf(a):vf(a)+0x60]), a):
    if x.mnemonic=='bl' and x.op_str=='#%#x'%tgt: put(x.address,NOP); log.append(('minimac AMFI policy',hex(x.address))); break
# 4) IOBlockStorageDevice ctor vptr -> real vtable vptr 0xfffffff008314d98
REAL_ZTV=0xfffffff008314d88
a=names['__ZN20IOBlockStorageDeviceC2EPK11OSMetaClass']
def movz(rd,imm16): return 0xD2800000|(imm16<<5)|rd
def movk(rd,imm16,sh): return 0xF2800000|((sh//16)<<21)|(imm16<<5)|rd
old=[movz(8,0xc820),movk(8,0xcb7,16),movk(8,0xfff0,32),movk(8,0xffff,48)]
f=vf(a)+0xc
cur=[struct.unpack_from('<I',d,f+4*i)[0] for i in range(4)]
assert cur==old, [hex(x) for x in cur]
vptr=REAL_ZTV+16
for i,w in enumerate([movz(8,vptr&0xffff),movk(8,(vptr>>16)&0xffff,16),movk(8,(vptr>>32)&0xffff,32),movk(8,0xffff,48)]): struct.pack_into('<I',d,f+4*i,w)
log.append(('IOBlockStorageDevice ctor vptr',hex(a+0xc)))
# 5) stale GOT slot for __ZTV20IOBlockStorageDevice
STALE=struct.pack('<Q',0xfffffff00cb7c810); n=0
for s in kc.segments:
    if s['name'] not in ('__DATA_CONST','__DATA'): continue
    b=bytes(d[s['fileoff']:s['fileoff']+s['filesize']]); i=b.find(STALE)
    while i>=0:
        if i%8==0:
            struct.pack_into('<Q',d,s['fileoff']+i,REAL_ZTV); n+=1; log.append(('ZTV slot',hex(s['va']+i)))
        i=b.find(STALE,i+8)
assert n==1, n
# 6) PongUfsBlock vtable: replace stale absolute entries with base chained words and rewire chain
zp=names['__ZTV12PongUfsBlock']; zb=REAL_ZTV
stale={0xb8:0xb7f5ec0,0x118:0xb7f5f18,0x170:0xb7f5fc8,0x5d8:0xb7f60d0,0x5e0:0xb7f60dc,0x5e8:0xb7f60e8,0x5f8:0xb7f610c}
for off,val in stale.items():
    w=struct.unpack_from('<Q',d,vf(zp+off))[0]; assert w==0xfffffff000000000+val, (hex(off),hex(w))
    wb=struct.unpack_from('<Q',d,vf(zb+off))[0]
    nw=(wb&~(0xfff<<51))|(2<<51)|(wb&(1<<63))
    if off==0x5f8: nw=(wb&~(0xfff<<51))|(8<<51)|(wb&(1<<63))
    struct.pack_into('<Q',d,vf(zp+off),nw)
for p in (0xb0,0x110,0x168,0x5d0,0x5f0):
    w=struct.unpack_from('<Q',d,vf(zp+p))[0]; struct.pack_into('<Q',d,vf(zp+p),(w&~(0xfff<<51))|(2<<51))
log.append(('PongUfsBlock vtable',hex(zp)))
open(OUT,'wb').write(d)
for k,v in log: print('  %-32s %s'%(k,v))
print('wrote',OUT)
