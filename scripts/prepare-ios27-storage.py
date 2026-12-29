#!/usr/bin/env python3
"""Derive storage imports from the iOS 27.0.1 (24A446) iPhone17,1 kernelcache."""
import argparse,json,os,re,shutil,struct,subprocess,sys
from pathlib import Path
DEVICE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(DEVICE/'scripts'))
sys.path.insert(0,str(DEVICE/'kits/NativePrelink'))
import pong_paths
import native_prelink as np
from kc_image import Image as KCImage
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--tree',type=Path,required=True)
p.add_argument('--kernel',type=Path,default=DEVICE/'apple/ios27-24A446/components/kernelcache.release.iphone17.decompressed/kernelcache.release.iphone17.decompressed')
p.add_argument('--reference-object',type=Path,help='reuse a compiled IOBlockStorageDevice reference.o (local diagnostics only)')
a=p.parse_args();out=DEVICE/'mac-build/storage-abi';out.mkdir(parents=True,exist_ok=True)
source=pong_paths.storage_headers()
IOSTORAGE_323='1b96f8f04b9dff4dc0277ac43625bf694e62c5aa'
if not source.is_dir() or not any(source.glob('*.h')):
    raise SystemExit(f'missing IOStorageFamily-323 headers: {source}')
revision=subprocess.check_output(['git','-C',source,'rev-parse','HEAD'],text=True).strip()
if revision!=IOSTORAGE_323:
    raise SystemExit(f'IOStorageFamily-323 must be peeled commit {IOSTORAGE_323} (annotated tag de8da905), found {revision}')
headers=out/'include/IOKit/storage';headers.mkdir(parents=True,exist_ok=True)
for f in source.glob('*.h'):shutil.copyfile(f,headers/f.name)
fw=a.tree/'.cache/fakeroot/System/Library/Frameworks/Kernel.framework/Versions/A';obj=out/'reference.o'
if a.reference_object:
 shutil.copyfile(a.reference_object.resolve(),obj)
else:
 env=dict(os.environ,DEVELOPER_DIR=str(pong_paths.developer_dir()))
 sdk=subprocess.check_output(['xcrun','--sdk','iphoneos','--show-sdk-path'],env=env,text=True).strip()
 macsdk=Path(subprocess.check_output(['xcrun','--sdk','macosx','--show-sdk-path'],env=env,text=True).strip())
 target_conditional=macsdk/'usr/include/TargetConditionals.h'
 if not target_conditional.is_file():
  target_conditional=DEVICE/'scripts/linux/TargetConditionals.h'
 shutil.copyfile(target_conditional,out/'include/TargetConditionals.h')
 cmd=['xcrun','--sdk','iphoneos','clang++','-target','arm64-apple-ios18.0','-isysroot',sdk,'-mkernel','-ffreestanding','-fno-builtin','-fno-exceptions','-fno-rtti','-std=gnu++17','-fblocks','-O2','-g','-DKERNEL=1','-DKERNEL_PRIVATE=1','-DXNU_KERNEL_PRIVATE=1','-I'+str(out/'include'),'-I'+str(fw/'PrivateHeaders'),'-I'+str(fw/'Headers'),'-Wno-deprecated-declarations','-Wno-c99-designator','-c',str(source/'IOBlockStorageDevice.cpp'),'-o',str(obj)]
 subprocess.run(cmd,env=env,check=True)
b=obj.read_bytes();m=np.macho(b);sc=next(o for c,o,l in m['commands'] if c==2);sy,n,st,sz=struct.unpack_from('<4I',b,sc+8)
ss=[]
for i in range(n):
 ix,k,_,_,v=struct.unpack_from('<IBBHQ',b,sy+i*16);ss.append((b[st+ix:b.index(b'\0',st+ix)].decode(),v,k))
vt=next(v for name,v,k in ss if name=='__ZTV20IOBlockStorageDevice');rel={}
for g in m['segments']:
 for s in g['sections']:
  if s['va']<=vt<s['va']+s['size']:
   ro,rc=struct.unpack_from('<II',b,s['command_offset']+56)
   for i in range(rc):
    at,w=struct.unpack_from('<II',b,ro+i*8)
    if w>>27&1 and w>>28==0 and w>>25&3==3:rel[s['va']+at]=ss[w&0xffffff][0]
methods=[]
while vt+16+len(methods)*8 in rel:methods.append(rel[vt+16+len(methods)*8])
if not 150<len(methods)<256:raise SystemExit('Unexpected public storage vtable size')
# The 24A446 iPhone kernelcache is an arm64e fileset with empty LC_SYMTAB
# entries. Its class vtables are still present, but their pointers are stored
# as chained fixups; decode them through the chained-fixup table instead of
# requiring symbol names. Pure-virtual slots all share the same runtime stub
# and identify the abstract IOBlockStorageDevice vtable among sibling classes.
raw=a.kernel.read_bytes();root=KCImage(raw);fixups=root.fixups()
io_name='com.apple.iokit.IOStorageFamily'
if io_name not in root.entries:raise SystemExit('24A446 kernelcache has no IOStorageFamily fileset entry')
_,io_off=root.entries[io_name];km=KCImage(raw,io_off)
const=next(s for s in km.segments if s['name']=='__DATA_CONST')
read_data=root.data
blob=read_data[const['fileoff']:const['fileoff']+const['filesize']]
count=len(methods);pure=[i for i,n in enumerate(methods) if 'pure_virtual' in n]
if not pure:raise SystemExit('public IOBlockStorageDevice vtable has no pure-virtual slots to fingerprint')
matches=[]
for at in range(0,len(blob)-(count+2)*8+1,8):
 if blob[at:at+16]!=bytes(16):continue
 pointers=[];complete=True
 for i in range(count):
  site=const['va']+at+16+i*8;fix=fixups.get(site)
  if fix is None:complete=False;break
  pointers.append(fix[0])
 if not complete:continue
 pure_points=[pointers[i] for i in pure]
 stub=max(set(pure_points),key=pure_points.count)
 if any(p!=stub for p in pure_points):continue
 matches.append((const['va']+at,pointers,stub))
if len(matches)!=1:raise SystemExit(f'24A446 storage interface vtable is ambiguous: {len(matches)} candidates (slots={count})')
table,pointers,_pure_stub=matches[0]
def adrp(pc,w):
 v=((w>>5&0x7ffff)<<2)|(w>>29&3);return (pc&~4095)+(v-(1<<21) if v&(1<<20) else v)*4096
# New kernelcache LTO can inline the abstract base constructor/destructor.
# Their public definitions only forward to IOService; emit source thunks in
# bind-ios27-storage.py and bind the real original vtable/metaclass.
words=struct.unpack('<8I',km.read(pointers[7],32));meta=None
for i in range(len(words)-3):
 x,add,ret=words[i:i+3]
 if x&0x9f00001f!=0x90000000 or add&0xffc003ff!=0x91000000 or ret!=0xd65f03c0:continue
 meta=adrp(pointers[7]+4*i,x)+(add>>10&4095);break
if meta is None:raise SystemExit('24A446 storage metaclass getter layout changed')
base=min(s['va'] for s in root.segments if s['name'].startswith('__PRELINK') and s['size']);fixed=0xfffffff00b000000;slide=fixed-base
bindings={name:pointers[i]+slide for i,name in enumerate(methods) if 'pure_virtual' not in name}
bindings.update({'__ZN20IOBlockStorageDevice10gMetaClassE':meta+slide,'__ZTV20IOBlockStorageDevice':table+slide})
report=dict(build='24A446',darwin='25.5.0',source=str(source),method_slots=count,vtable=hex(table),pure_virtual_stub=hex(_pure_stub),fixed_prelink_base=hex(fixed),bindings={k:hex(v) for k,v in bindings.items()},methods=[dict(slot=i,reference_name=n) for i,n in enumerate(methods)],image_verification='skipped by request')
(out/'bindings-layout.json').write_text(json.dumps(report,indent=2)+'\n');print(f'Derived {len(bindings)} original storage imports from 24A446 ({count} slots)')
