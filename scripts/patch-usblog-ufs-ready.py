p='/root/12s-ios/xnu-12377-fuzz/bsd/dev/k60_usblog.c'
t=open(p).read()
old='''	for (; waited < 180; waited++) {
		if (smmu_ufs_done(smmu)) {
			break;
		}
		ud_sleep_ms(500);
	}
	if (!smmu_ufs_done(smmu)) {
		printf("K60 USBLOG: UFS SMMU not ready after 90 s; USB skipped, boot continues\\n");
		ud_worker_exit();
	}'''
new='''	/*
	 * xnu-12377 PONG port: do not poll the apps SMMU registers here. Measured on
	 * this board: every SMR read succeeds until the UFS stream 0xe0 appears, and
	 * the very next SMR read (while NativeUfs is still writing S2CR/CB for its
	 * own stream) takes a synchronous external abort (ESR 0x96000010, FAR = the
	 * SMMU mapping), with either io_map() or IOMemoryDescriptor mappings. The
	 * NativeUfs driver is linked into this kernel and exports its ready flag,
	 * so wait on that instead of racing the SMMU register interface.
	 */
	for (; waited < 180; waited++) {
		if (pong_ufs_ready()) {
			break;
		}
		ud_sleep_ms(500);
	}
	if (!pong_ufs_ready()) {
		printf("K60 USBLOG: UFS transport not ready after 90 s; USB skipped, boot continues\\n");
		ud_worker_exit();
	}'''
assert t.count(old)==1
t=t.replace(old,new)
anchor='extern vm_offset_t native_pong_io_map(uint64_t, uint64_t);\n'
assert t.count(anchor)==1
t=t.replace(anchor,anchor+'extern bool pong_ufs_ready(void);   /* NativeUfs: apps-SMMU stream 0xe0 takeover complete */\n')
open(p,'w').write(t); print('patched: UFS wait uses pong_ufs_ready()')
