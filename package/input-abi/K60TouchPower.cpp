// SPDX-License-Identifier: BSD-2-Clause-Patent
// K60 touch IOVDD: pm8350c_l2 (RPMh VRM address 0x42c00, 1800 mV) through the
// APSS DRV2 TCS3 lease. This is the iOS 16.6.1 PongAdreno vote logic reduced
// to the single measured touch rail; cmd-db was verified to give this address
// (docs/research/touch/POWER-RPMH-LDOC2.md:33-37). The 16 line used the same
// 0x17a20000 DRV2 window and the same two-command voltage+enable sequence.
#include <IOKit/IOLib.h>
#include <IOKit/IOMemoryDescriptor.h>
#include <kern/clock.h>
#include <sys/errno.h>
#include <stdint.h>
#include <stdbool.h>

struct K60TouchMap { IOMemoryMap *keep; uintptr_t cpu; size_t bytes; };
static K60TouchMap rsc_map;
static bool k60_io_failed;
static bool tcs3_quarantined;

static bool map_physical(K60TouchMap &m, uint64_t physical, size_t bytes)
{
	if (m.cpu) return true;
	IOMemoryDescriptor *memory = IOMemoryDescriptor::withPhysicalAddress(physical, bytes, kIODirectionInOut);
	if (!memory) return false;
	IOMemoryMap *map = memory->map(kIOMapAnywhere | kIOMapInhibitCache);
	memory->release();
	if (!map) return false;
	m.cpu = (uintptr_t)map->getVirtualAddress();
	m.bytes = bytes;
	m.keep = map;
	return m.cpu != 0;
}

static uint32_t rd(size_t at, bool *failed)
{
	if (rsc_map.bytes < 4 || (at & 3) || at > rsc_map.bytes - 4) { *failed = true; return 0; }
	return *(volatile uint32_t *)(rsc_map.cpu + at);
}

static void wr(size_t at, uint32_t value, bool *failed)
{
	if (rsc_map.bytes < 4 || (at & 3) || at > rsc_map.bytes - 4) { *failed = true; return; }
	__asm__ volatile("dsb sy" ::: "memory");
	*(volatile uint32_t *)(rsc_map.cpu + at) = value;
	__asm__ volatile("dsb sy" ::: "memory");
}

static uint64_t microseconds(void)
{
	clock_sec_t s; clock_usec_t u;
	clock_get_system_microtime(&s, &u);
	return (uint64_t)s * 1000000 + u;
}

static bool poll(size_t at, uint32_t mask, uint32_t wanted, unsigned us, bool *failed)
{
	uint64_t begin = microseconds();
	for (unsigned n = 0; n < us && microseconds() - begin < us; n++) {
		uint32_t current = rd(at, failed);
		if (*failed) return false;
		if ((current & mask) == wanted) return true;
		IODelay(1);
	}
	return false;
}

extern "C" void pong_rpmh_lock(void);
extern "C" void pong_rpmh_unlock(void);

static int k60_vote_touch_rail(void)
{
	if (tcs3_quarantined) return EIO;
	const uint32_t rail = 0x42c00;
	static uint32_t retained_voltage = 1800;
	bool failed = false;
	uint32_t caps = rd(0xc, &failed);
	unsigned count = (caps >> 12) & 63, ncpt = (caps >> 27) & 31;
	if (failed) return EIO;
	if (count < 8 || ncpt < 2) return ENXIO;
	if (ncpt > 16) return EINVAL;
	const size_t base = 0xd00 + 3 * 0x2a0, other = 0xd00 + 4 * 0x2a0;
	uint32_t idle = rd(base + 0x18, &failed), control = rd(base + 0x14, &failed);
	uint32_t enabled = rd(base + 0x1c, &failed);
	if (failed) return EIO;
	if (!idle || enabled || (control & (1u << 24))) return EBUSY;
	uint32_t voltage = retained_voltage;
	for (unsigned tcs = 3; tcs <= 4; tcs++) for (unsigned command = 0; command < ncpt; command++) {
		size_t slot = 0xd00 + tcs * 0x2a0 + 0x34 + 20 * command;
		uint32_t address = rd(slot, &failed), value = rd(slot + 4, &failed);
		if (failed) return EIO;
		if (address == rail) {
			if (value < 1800 || value > 1980) return EINVAL;
			if (value > voltage) voltage = value;
		} else if (address == rail + 4 && value > 1) return EINVAL;
	}
	uint32_t other_idle = rd(other + 0x18, &failed);
	uint32_t other_enabled = rd(other + 0x1c, &failed);
	if (failed) return EIO;
	if (other_enabled & ~((1u << ncpt) - 1)) return EINVAL;
	if (!other_idle && !other_enabled) return EBUSY;
	for (unsigned i = 0; i < ncpt; i++) if (other_enabled & (1u << i)) {
		uint32_t address = rd(other + 0x34 + 20 * i, &failed);
		if (failed) return EIO;
		if (address == rail || address == rail + 4) return EBUSY;
	}
	tcs3_quarantined = true;
	wr(0xd00, rd(0xd00, &failed) & ~(1u << 3), &failed);
	control &= ~(1u << 24); wr(base + 0x14, control, &failed);
	if (!poll(base + 0x14, ~0u, control, 500, &failed)) return failed ? EIO : ETIMEDOUT;
	control &= ~(1u << 16); wr(base + 0x14, control, &failed);
	if (!poll(base + 0x14, ~0u, control, 500, &failed)) return failed ? EIO : ETIMEDOUT;
	wr(base + 0x1c, 0, &failed); wr(0xd08, 1u << 3, &failed);
	if (!poll(0xd04, 1u << 3, 0, 500, &failed)) return failed ? EIO : ETIMEDOUT;
	const uint32_t addresses[] = { rail, rail + 4 }, values[] = { voltage, 1 };
	for (unsigned i = 0; i < 2; i++) {
		wr(base + 0x30 + 20 * i, 0x10108, &failed);
		wr(base + 0x34 + 20 * i, addresses[i], &failed);
		wr(base + 0x38 + 20 * i, values[i], &failed);
	}
	wr(base + 0x10, 3, &failed); wr(base + 0x1c, 3, &failed);
	wr(base + 0x14, 1u << 16, &failed);
	if (!poll(base + 0x14, ~0u, 1u << 16, 500, &failed)) return failed ? EIO : ETIMEDOUT;
	wr(base + 0x14, (1u << 16) | (1u << 24), &failed);
	bool complete = false, progressed = false;
	uint32_t first = 0, second = 0;
	uint64_t began = microseconds();
	for (unsigned n = 0; n < 10000 && microseconds() - began < 100000; n++) {
		first = rd(base + 0x3c, &failed); second = rd(base + 0x50, &failed);
		idle = rd(base + 0x18, &failed);
		if (failed) return EIO;
		bool commands = (first & 0x10100) == 0x10100 && (second & 0x10100) == 0x10100;
		if (!commands || !idle) progressed = true;
		if (commands && idle && (progressed || (rd(0xd04, &failed) & (1u << 3)))) { complete = true; break; }
		IODelay(10);
	}
	if (!complete || failed) return failed ? EIO : ETIMEDOUT;
	wr(base + 0x1c, 0, &failed); wr(0xd08, 1u << 3, &failed);
	wr(base + 0x14, rd(base + 0x14, &failed) & ~(1u << 24), &failed);
	if (failed) return EIO;
	retained_voltage = voltage;
	tcs3_quarantined = false;
	printf("K60-TOUCH: IOVDD VRM ack rail=0x%x voltage=%u\n", rail, voltage);
	return 0;
}

extern "C" int k60_touch_iovdd_enable(void)
{
	int error = 0;
	pong_rpmh_lock();
	if (k60_io_failed) error = EIO;
	else if (!map_physical(rsc_map, 0x17a20000, 0x10000)) {
		printf("K60-TOUCH: RSC DRV2 mapping failed\n");
		error = ENXIO;
	} else {
		error = k60_vote_touch_rail();
	}
	pong_rpmh_unlock();
	if (error) printf("K60-TOUCH: IOVDD vote failed err=%d\n", error);
	return error;
}
