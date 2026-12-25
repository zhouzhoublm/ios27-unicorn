p='/root/12s-ios/xnu-12377-fuzz/bsd/kern/kern_trustcache.c'
t=open(p).read()
old='''/* Mutable part of the runtime */
TrustCacheMutableRuntime_t trust_cache_mut_rt_storage;
SECURITY_READ_ONLY_LATE(TrustCacheMutableRuntime_t*) trust_cache_mut_rt = &trust_cache_mut_rt_storage;
'''
new='''/*
 * Mutable part of the runtime.
 *
 * The kernel only allocates this runtime; the TrustCache implementation in
 * AMFI owns its layout.  The newer AMFI in this kernel keeps two loadable
 * lists in TrustCacheMutableRuntime_t, while the SDK header this tree is
 * compiled against declares only one.  trustCacheInitializeRuntime() clears
 * only the declared part, so without extra room the second list head would
 * alias the adjacent trust_cache_rt_lock and the first AMFI query would
 * treat the initialised lock word as a TrustCache_t pointer and fault
 * (observed: pc 0xfffffff00921b360, ldar of mutableRT[1]).  Reserve zeroed
 * room past the declared type: static storage is zero-initialised and the
 * initialiser never writes it, so the extra list heads stay NULL.
 */
static struct {
	TrustCacheMutableRuntime_t runtime;
	uint64_t reserved[7];
} trust_cache_mut_rt_reserved;
SECURITY_READ_ONLY_LATE(TrustCacheMutableRuntime_t*) trust_cache_mut_rt = &trust_cache_mut_rt_reserved.runtime;
'''
assert t.count(old)==1
t=t.replace(old,new)
open(p,'w').write(t); print('patched kern_trustcache.c mutable runtime layout')
