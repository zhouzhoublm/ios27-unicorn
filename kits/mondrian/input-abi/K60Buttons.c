/* K60 (mondrian / SM8475) physical buttons (Power, Volume Up, Volume Down) for iOS 27.
 * Ported from the 8/8 device-verified iOS 16.6.1 pong_buttons.c in this repository
 * (read-only SPMI PMIC arbiter observer; zero PMIC configuration/reset/supply writes).
 * Feeds K60HidInput.cpp via native_buttons_set_sink() using Consumer Report 2 bits:
 *   bit 1 (0x02) = Power (0x30)
 *   bit 2 (0x04) = Volume Increment (0xE9)
 *   bit 3 (0x08) = Volume Decrement (0xEA)
 */
#include <kern/clock.h>
#include <kern/thread.h>
#include <kern/sched_prim.h>
#include <libkern/libkern.h>
#include <mach/mach_types.h>
#include <pexpert/pexpert.h>
#include <sys/systm.h>
#include <stdint.h>
#include <stdbool.h>

extern vm_offset_t ml_io_map(vm_offset_t phys_addr, vm_size_t size);
extern kern_return_t thread_terminate(thread_t thread);

#define K60_BTN_POWER_BIT 0x02u
#define K60_BTN_VOLUP_BIT 0x04u
#define K60_BTN_VOLDN_BIT 0x08u

#define K60_SPMI_CORE_BASE 0x0c400000ULL
#define K60_SPMI_CNFG_BASE 0x0c42d000ULL
#define K60_SPMI_OBS_BASE  0x0c440000ULL
#define K60_PON_PPID       0x013u
#define K60_VOLUP_PPID     0x18du

static void (*k60_btn_sink_cb)(void *, uint32_t);
static void *k60_btn_sink_ctx;
static uint32_t k60_btn_mask;
static uint32_t k60_btn_started;

void native_buttons_set_sink(void (*callback)(void *, uint32_t), void *context)
{
	__atomic_store_n(&k60_btn_sink_ctx, context, __ATOMIC_RELEASE);
	__atomic_store_n(&k60_btn_sink_cb, callback, __ATOMIC_RELEASE);
}

static void k60_btn_emit(uint32_t mask)
{
	k60_btn_mask = mask;
	void (*cb)(void *, uint32_t) = __atomic_load_n(&k60_btn_sink_cb, __ATOMIC_ACQUIRE);
	void *ctx = __atomic_load_n(&k60_btn_sink_ctx, __ATOMIC_ACQUIRE);
	if (cb)
		cb(ctx, mask);
	else
		printf("K60-KEYS: WARN sink is NULL (mask=0x%x)\n", mask);
}

static vm_offset_t spmi_core, spmi_cnfg, spmi_obs;
static bool spmi_v7;
static uint32_t spmi_channels;

struct k60_btn_periph {
	uint16_t ppid;
	uint16_t channel;
	bool found;
};
static struct k60_btn_periph g_pon = { .ppid = K60_PON_PPID };
static struct k60_btn_periph g_pin = { .ppid = K60_VOLUP_PPID };

struct k60_btn_key {
	const char *name;
	uint32_t bit;
	bool usable;
	bool live;
	bool last;
	bool down;
};
static struct k60_btn_key g_keys[3] = {
	{ .name = "power",   .bit = K60_BTN_POWER_BIT },
	{ .name = "vol-up",  .bit = K60_BTN_VOLUP_BIT },
	{ .name = "vol-dn",  .bit = K60_BTN_VOLDN_BIT },
};

static uint32_t spmi_rd(vm_offset_t a)
{
	return *(volatile uint32_t *)a;
}

static void spmi_wr(vm_offset_t a, uint32_t v)
{
	*(volatile uint32_t *)a = v;
	__asm__ volatile("dsb sy" ::: "memory");
}

static void k60_btn_find_channel(struct k60_btn_periph *p)
{
	for (uint32_t i = 0; i < spmi_channels; i++) {
		uint32_t map = spmi_rd(spmi_core + (spmi_v7 ? 0x2000u : 0x900u) + 4u * i);
		if (!map || ((map >> 8) & 0xfffu) != p->ppid)
			continue;
		unsigned owner = spmi_rd(spmi_cnfg + (spmi_v7 ? 0u : 0x700u) + 4u * i) & 7u;
		if (!p->found || owner == 0u) {
			p->found = true;
			p->channel = (uint16_t)i;
		}
	}
}

static bool k60_btn_read_regs(const struct k60_btn_periph *p, uint8_t reg, uint8_t *out, unsigned count)
{
	if (!p->found || !count || count > 8u)
		return false;
	vm_offset_t ch = spmi_obs + (vm_offset_t)(spmi_v7 ? 0x20UL : 0x80UL) * p->channel;
	uint64_t limit = 0;
	clock_interval_to_deadline(2000, NSEC_PER_USEC, &limit);
	/* Extended-read-long observer command; never writes a PMIC register. */
	spmi_wr(ch, (1u << 27) | ((uint32_t)reg << 4) | (count - 1u));
	uint32_t status;
	do {
		status = spmi_rd(ch + 8u);
	} while (!(status & 1u) && mach_absolute_time() < limit);
	if ((status & 0xfu) != 1u)
		return false;
	uint32_t data[2] = { spmi_rd(ch + 0x18u), count > 4u ? spmi_rd(ch + 0x1cu) : 0u };
	for (unsigned i = 0; i < count; i++)
		out[i] = (uint8_t)(data[i / 4u] >> (8u * (i % 4u)));
	return true;
}

static void k60_btn_look(struct k60_btn_key *k, bool down)
{
	bool steady = (k->last == down);
	k->last = down;
	if (!k->usable || !steady)
		return;
	if (!k->live) {
		if (!down)
			k->live = true;
		return;
	}
	if (k->down == down)
		return;
	k->down = down;
	uint32_t next_mask = down ? (k60_btn_mask | k->bit) : (k60_btn_mask & ~k->bit);
	k60_btn_emit(next_mask);
	printf("K60-KEYS: %s %s (mask=0x%x)\n", k->name, down ? "down" : "up", next_mask);
}

static void k60_buttons_thread(__unused void *arg, __unused wait_result_t result)
{
	spmi_core = ml_io_map(K60_SPMI_CORE_BASE, 0x3000);
	spmi_cnfg = ml_io_map(K60_SPMI_CNFG_BASE, 0x4000);
	spmi_obs  = ml_io_map(K60_SPMI_OBS_BASE,  0x80000);
	if (!spmi_core || !spmi_cnfg || !spmi_obs) {
		printf("K60-KEYS: PMIC window mapping failed; SKIP\n");
		goto out;
	}
	uint32_t version = spmi_rd(spmi_core);
	if (version < 0x50000000u || version >= 0x80000000u) {
		printf("K60-KEYS: unsupported arbiter version 0x%x; SKIP\n", version);
		goto out;
	}
	spmi_v7 = (version >= 0x70000000u);
	spmi_channels = spmi_rd(spmi_core + 4u) & 0x7ffu;
	if (!spmi_channels || spmi_channels > (spmi_v7 ? 1024u : 512u)) {
		printf("K60-KEYS: invalid channel count %u; SKIP\n", spmi_channels);
		goto out;
	}
	k60_btn_find_channel(&g_pon);
	k60_btn_find_channel(&g_pin);

	uint8_t id[2] = {0, 0}, state = 0, cfg[8] = {0};
	if (k60_btn_read_regs(&g_pon, 4, id, 2) && id[0] == 1 && id[1] == 9 &&
	    k60_btn_read_regs(&g_pon, 0x10, &state, 1)) {
		g_keys[0].usable = g_keys[2].usable = true;
		g_keys[0].last = (state & 0x80u) != 0u;
		g_keys[2].last = (state & 0x40u) != 0u;
	}
	if (k60_btn_read_regs(&g_pin, 4, id, 2) && id[0] == 0x10 && id[1] >= 0x10 && id[1] <= 0x13 &&
	    k60_btn_read_regs(&g_pin, 0x40, cfg, 8) && (cfg[0] & 3u) == 0u &&
	    (cfg[2] & 7u) < 4u && (cfg[6] & 0x80u) &&
	    k60_btn_read_regs(&g_pin, 0x10, &state, 1)) {
		g_keys[1].usable = true;
		g_keys[1].last = (state & 1u) == 0u;
	}
	if (!(g_keys[0].usable || g_keys[1].usable)) {
		printf("K60-KEYS: no verified input peripheral (pon=%u/%u pin=%u/%u); SKIP\n",
		       g_pon.found, g_pon.channel, g_pin.found, g_pin.channel);
		goto out;
	}
	for (unsigned i = 0; i < 3; i++)
		g_keys[i].live = g_keys[i].usable && !g_keys[i].last;

	printf("K60-KEYS: arbiter v%u channels=%u PON=%u GPIO6=%u; power=%u up=%u down=%u\n",
	       spmi_v7 ? 7u : 5u, spmi_channels, g_pon.channel, g_pin.channel,
	       g_keys[0].usable, g_keys[1].usable, g_keys[2].usable);

	unsigned failures = 0;
	for (;;) {
		bool good = true;
		if (g_keys[0].usable) {
			if (k60_btn_read_regs(&g_pon, 0x10, &state, 1)) {
				k60_btn_look(&g_keys[0], (state & 0x80u) != 0u);
				k60_btn_look(&g_keys[2], (state & 0x40u) != 0u);
			} else {
				good = false;
			}
		}
		if (g_keys[1].usable) {
			if (k60_btn_read_regs(&g_pin, 0x10, &state, 1))
				k60_btn_look(&g_keys[1], (state & 1u) == 0u);
			else
				good = false;
		}
		failures = good ? 0u : (failures + 1u);
		if (failures >= 8u) {
			if (k60_btn_mask != 0u)
				k60_btn_emit(0u);
			printf("K60-KEYS: repeated observer read failure; stop polling\n");
			break;
		}
		uint64_t deadline = 0;
		clock_interval_to_deadline(16, NSEC_PER_MSEC, &deadline);
		assert_wait_deadline((event_t)g_keys, THREAD_UNINT, deadline);
		thread_block(THREAD_CONTINUE_NULL);
	}
out:
	thread_terminate(current_thread());
}

void k60_buttons_start(void)
{
	uint32_t enabled = 1u;
	(void)PE_parse_boot_argn("k60_buttons", &enabled, sizeof(enabled));
	if (!enabled)
		return;
	if (__atomic_exchange_n(&k60_btn_started, 1u, __ATOMIC_ACQ_REL))
		return;
	thread_t t = THREAD_NULL;
	if (kernel_thread_start(k60_buttons_thread, NULL, &t) == KERN_SUCCESS && t != THREAD_NULL)
		thread_deallocate(t);
}
