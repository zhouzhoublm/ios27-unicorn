import sys,struct,capstone
sys.path.insert(0,'/root/12s-ios/UniXNU/kits/XnuPrelink')
from kc_image import Image
SRC='/root/12s-ios/out/kernel-prelinked-ios27-tc1-fix.macho'
OUT='/root/12s-ios/out/kernel-prelinked-ios27-tc1c.macho'
d=bytearray(open(SRC,'rb').read()); kc=Image(bytes(d))
def vf(va):
    for s in kc.segments:
        if s['va']<=va<s['va']+s['filesize']: return s['fileoff']+va-s['va']
md=capstone.Cs(capstone.CS_ARCH_ARM64,capstone.CS_MODE_ARM); md.skipdata=True
site=0xfffffff00b4293f4
print('orig:',[hex(x) for x in struct.unpack_from('<5I',d,vf(site))])
for x in md.disasm(bytes(d[vf(site):vf(site)+0x20]),site): print('   %x %s %s'%(x.address,x.mnemonic,x.op_str))
# keep pacibsp at +0; at +4: mov w0,#0 ; retab
assert struct.unpack_from('<I',d,vf(site))[0]==0xD503237F
struct.pack_into('<I',d,vf(site)+4,0x52800000)   # mov w0,#0
struct.pack_into('<I',d,vf(site)+8,0xD65F0FFF)   # retab
print('patched:')
for x in md.disasm(bytes(d[vf(site):vf(site)+12]),site): print('   %x %s %s'%(x.address,x.mnemonic,x.op_str))
open(OUT,'wb').write(d); print('wrote',OUT)
