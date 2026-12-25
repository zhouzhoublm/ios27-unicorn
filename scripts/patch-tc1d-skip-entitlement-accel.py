import sys,struct,capstone
sys.path.insert(0,'/root/12s-ios/UniXNU/kits/XnuPrelink')
from kc_image import Image
SRC='/root/12s-ios/out/kernel-prelinked-ios27-tc1c.macho'
OUT='/root/12s-ios/out/kernel-prelinked-ios27-tc1d.macho'
d=bytearray(open(SRC,'rb').read()); kc=Image(bytes(d))
def vf(va):
    for s in kc.segments:
        if s['va']<=va<s['va']+s['filesize']: return s['fileoff']+va-s['va']
md=capstone.Cs(capstone.CS_ARCH_ARM64,capstone.CS_MODE_ARM); md.skipdata=True
site=0xfffffff00b173a98
print('orig:',[hex(x) for x in struct.unpack_from('<4I',d,vf(site))])
for x in md.disasm(bytes(d[vf(site):vf(site)+0x18]),site): print('   %x %s %s'%(x.address,x.mnemonic,x.op_str))
assert struct.unpack_from('<I',d,vf(site))[0]==0xD503245F
assert struct.unpack_from('<I',d,vf(site)+8)[0]==0xD503237F
struct.pack_into('<I',d,vf(site)+12,0x52800000)
struct.pack_into('<I',d,vf(site)+16,0xD65F0FFF)
print('patched:')
for x in md.disasm(bytes(d[vf(site):vf(site)+20]),site): print('   %x %s %s'%(x.address,x.mnemonic,x.op_str))
open(OUT,'wb').write(d); print('wrote',OUT)

