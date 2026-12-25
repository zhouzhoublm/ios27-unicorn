import re
# ---- NativeUfs.cpp: export a C-callable device mapping helper (IOMemoryDescriptor path) ----
p='/root/12s-ios/UniXNU-unicorn-27/drivers/NativeUfs/NativeUfs.cpp'
t=open(p).read()
helper='''
// Device-memory mapping for kernel-proper drivers that run after IOKit is up
// (k60_usblog CDC console). The xnu-12377 PONG port's late io_map() path
// (kmem_alloc KMA_IO + pmap_map) yields VAs whose device reads take a
// synchronous external abort, while this IOMemoryDescriptor path is what the
// UFS transport already uses for the same SMMU/GCC/controller registers.
// Mappings are kept alive for the life of the kernel.
extern "C" vm_offset_t native_pong_io_map (uint64_t physical, uint64_t bytes)
{
  static IOMemoryMap * kept[24];
  static unsigned keptCount;
  IOMemoryDescriptor * memory = IOMemoryDescriptor::withPhysicalAddress (
      physical, bytes, kIODirectionInOut);
  if (!memory) return 0;
  IOMemoryMap * map = memory->map (kIOMapAnywhere | kIOMapInhibitCache);
  memory->release ();
  if (!map) return 0;
  if (keptCount < 24) kept[keptCount++] = map;
  return static_cast<vm_offset_t> (map->getVirtualAddress ());
}

extern "C" bool pong_ufs_transport_start(IOService *);
'''
anchor='extern "C" bool pong_ufs_transport_start(IOService *);\n'
assert t.count(anchor)==1
t=t.replace(anchor,helper.lstrip('\n'))
open(p,'w').write(t); print('NativeUfs.cpp: helper added')

# ---- k60_usblog.c: late MMIO mappings go through the IOKit path ----
p='/root/12s-ios/xnu-12377-fuzz/bsd/dev/k60_usblog.c'
t=open(p).read()
t=t.replace('extern vm_offset_t ml_io_map(vm_offset_t, vm_size_t);\n',
'''extern vm_offset_t ml_io_map(vm_offset_t, vm_size_t);
/*
 * xnu-12377 PONG port: after VM/IOKit are up, io_map() (kmem_alloc KMA_IO +
 * pmap_map) yields device mappings whose reads take a synchronous external
 * abort (ESR 0x96000010 at the apps-SMMU mapping), while the same registers
 * read fine through IOMemoryDescriptor mappings (NativeUfs). The early
 * arm_init probe keeps ml_io_map (boot-time pmap_map_bd path, which works);
 * every later mapping uses native_pong_io_map().
 */
extern vm_offset_t native_pong_io_map(uint64_t, uint64_t);
#include <kern/startup.h>
static vm_offset_t usblog_map(vm_offset_t pa, vm_size_t size)
{
	if (startup_phase >= STARTUP_SUB_KMEM && native_pong_io_map) {
		vm_offset_t va = native_pong_io_map((uint64_t)pa, (uint64_t)size);
		if (va) return va;
	}
	return ml_io_map(pa, size);
}
''',1)
# replace all ml_io_map( call sites except the declaration/early probe wrapper
lines=t.split('\n'); out=[]; n=0
for l in lines:
    if 'ml_io_map(' in l and 'extern' not in l and 'return ml_io_map' not in l and 'usblog_map' not in l:
        l=l.replace('ml_io_map(','usblog_map('); n+=1
    out.append(l)
open(p,'w').write('\n'.join(out)); print('k60_usblog.c: replaced',n,'call sites')
