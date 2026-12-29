p='/root/12s-ios/xnu-12377-fuzz/bsd/dev/k60_usblog.c'
t=open(p).read()
anchor='static void ud_hb(void *a __unused, wait_result_t w __unused){int c;for(;;){uint64_t d;printf("K60 USBLOG: st=%d ev=%u cfg=%d dtr=%d fl=%d\\n",us,ud.events,ud.configured,ud.dtr,ud.failed);clock_interval_to_deadline(2000,NSEC_PER_MSEC,&d);(void)assert_wait_deadline(&c,THREAD_UNINT,d);thread_block(THREAD_CONTINUE_NULL);}}\n'
assert t.count(anchor)==1
hook='''
/*
 * Panic-time log drain. panic() stops the other threads (cpus=1), so the
 * worker can never send the panic text that the console mirror already holds.
 * pong_panic_reset_hook() runs at the very end of panic(), after the whole
 * banner/backtrace went consdebug_putc -> console_write_char -> ramoops
 * mirror. Drain that tail synchronously here with the worker's own TX path,
 * polling the DWC3 event ring for completion (no threads, no sleep).
 */
static void
k60_usblog_panic_flush(void)
{
	unsigned idle = 0;
	if (!ud.started || !ud.configured || !ud.dtr || ud.failed) {
		return;
	}
	for (unsigned i = 0; i < 400000; i++) {
		ud_events();
		ud_console();
		if (ud.tx_active) {
			idle = 0;
		} else {
			idle++;
		}
		if (idle >= 3000) {
			break;
		}
		delay(20);
	}
}
extern void (*pong_panic_reset_hook)(void);
'''
t=t.replace(anchor,anchor+hook)
a2='\tus = 4;\n'
assert t.count(a2)==1
t=t.replace(a2,a2+'\tpong_panic_reset_hook = k60_usblog_panic_flush;\n')
open(p,'w').write(t); print('patched panic flush hook')
