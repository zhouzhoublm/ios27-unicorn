// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2026, UniXNU contributors.
// K60 (mondrian / SM8475) iOS 27 ADSP PAS1 + physical battery lifecycle glue.
//
// Design:
// 1. k60_battery27_arm() runs from bsd_autoconf() while __KLDDATA is still
//    mapped. It snapshots the 23.5 MB K60A ADSP carrier container from
//    __KLDDATA,__k60adsp into a transient kernel heap buffer (IOMallocData)
//    and spawns a worker thread that waits for the K60DATA deploy point.
// 2. k60_battery27_late_start() releases the worker right after K60DATA mounts
//    (when k60_usblog CDC console is already streaming, K60Touch TCS3 voting
//    has finished, and ~25 s before PongAdreno starts PAS13/RPMh).
// 3. The worker runs k60_adsp_handoff_publish() (Route A QMP + TCS4 lcx/lmx,
//    SMEM 429/478/479/480, PAS1 INIT_IMAGE/MEM_SETUP/load/AUTH_AND_RESET,
//    SMP2P 443 ready, 104 B /chosen/k60-adsp-glink-handoff), immediately frees
//    the transient 23.5 MB ADSP blob copy (IOFreeData), and then calls
//    k60_physical_battery_start() to publish K60Battery (IOPMPowerSource).
#include <IOKit/IOLib.h>
#include <kern/thread.h>
#include <pexpert/pexpert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "K60AdspImageReader.h"

extern "C" {

extern const uint8_t k60_adsp_kld_blob[];
extern const uint64_t k60_adsp_kld_blob_len;

/* K60AdspImageReader.c checks k60_adsp_blob_len first and falls back to
 * k60_adsp_legacy_reader() when len == 0. Keep the linked symbol empty so
 * late execution reads exclusively from the transient heap snapshot. */
extern const uint8_t k60_adsp_blob[1] = { 0 };
extern const uint64_t k60_adsp_blob_len = 0;

extern int k60_adsp_handoff_publish(void);
extern void k60_physical_battery_start(void);

static uint8_t *g_adsp_blob_copy;
static size_t g_adsp_blob_copy_len;
static volatile uint32_t g_battery_armed;
static volatile uint32_t g_battery_late_go;

int k60_adsp_legacy_reader(K60AdspReader *r)
{
    uint8_t *copy = __atomic_load_n(&g_adsp_blob_copy, __ATOMIC_ACQUIRE);
    size_t len = __atomic_load_n(&g_adsp_blob_copy_len, __ATOMIC_ACQUIRE);
    if (!copy || !len) {
        return K60AdspReaderMissing;
    }
    return k60_adsp_reader_blob(r, copy, len);
}

static void k60_battery27_free_blob(void)
{
    uint8_t *copy = __atomic_exchange_n(&g_adsp_blob_copy, (uint8_t *)nullptr, __ATOMIC_ACQ_REL);
    size_t len = __atomic_exchange_n(&g_adsp_blob_copy_len, (size_t)0, __ATOMIC_ACQ_REL);
    if (copy && len) {
        IOFreeData(copy, len);
        IOLog("K60-BAT27: freed transient ADSP blob %zu bytes\n", len);
    }
}

static void k60_battery27_worker(void *, wait_result_t)
{
    IOLog("K60-BAT27: worker armed, waiting for K60DATA\n");
    while (!__atomic_load_n(&g_battery_late_go, __ATOMIC_ACQUIRE)) {
        IOSleep(100);
    }
    IOLog("K60-BAT27: K60DATA ready; starting ADSP PAS1 Route A bring-up\n");
    int pub_rc = k60_adsp_handoff_publish();
    IOLog("K60-BAT27: handoff_publish rc=%d\n", pub_rc);
    /* Stage 3 image loading completed (or aborted) inside handoff_publish;
     * no further carrier reads happen after publish returns. */
    k60_battery27_free_blob();
    if (pub_rc == 0) {
        IOLog("K60-BAT27: starting physical IOPMPowerSource\n");
        k60_physical_battery_start();
    } else {
        IOLog("K60-BAT27: ADSP handoff failed rc=%d; battery source not started\n", pub_rc);
    }
    thread_terminate(current_thread());
}

void k60_battery27_arm(void)
{
    unsigned enabled = 0;
    if (!PE_parse_boot_argn("k60_battery", &enabled, sizeof(enabled)) || enabled == 0) {
        return;
    }
    if (__atomic_exchange_n(&g_battery_armed, 1u, __ATOMIC_ACQ_REL)) {
        return;
    }
    uint64_t len = k60_adsp_kld_blob_len;
    if (len < 12u || len > 64u * 1024u * 1024u) {
        IOLog("K60-BAT27: no embedded ADSP carrier blob (len=%llu); staying inert\n",
            (unsigned long long)len);
        return;
    }
    if (memcmp(k60_adsp_kld_blob, "K60A", 4) != 0) {
        IOLog("K60-BAT27: embedded ADSP carrier magic invalid; staying inert\n");
        return;
    }
    uint8_t *copy = static_cast<uint8_t *>(IOMallocData(static_cast<size_t>(len)));
    if (!copy) {
        IOLog("K60-BAT27: IOMallocData(%llu) failed; staying inert\n",
            (unsigned long long)len);
        return;
    }
    memcpy(copy, k60_adsp_kld_blob, static_cast<size_t>(len));
    __atomic_store_n(&g_adsp_blob_copy_len, static_cast<size_t>(len), __ATOMIC_RELEASE);
    __atomic_store_n(&g_adsp_blob_copy, copy, __ATOMIC_RELEASE);
    IOLog("K60-BAT27: snapshotted ADSP carrier blob %llu bytes from __KLDDATA\n",
        (unsigned long long)len);

    thread_t t = THREAD_NULL;
    kern_return_t kr = kernel_thread_start(k60_battery27_worker, nullptr, &t);
    if (kr == KERN_SUCCESS && t != THREAD_NULL) {
        thread_deallocate(t);
    } else {
        IOLog("K60-BAT27: kernel_thread_start failed rc=0x%x\n", (unsigned)kr);
        k60_battery27_free_blob();
    }
}

void k60_battery27_late_start(void)
{
    if (!__atomic_load_n(&g_battery_armed, __ATOMIC_ACQUIRE)) {
        return;
    }
    if (__atomic_exchange_n(&g_battery_late_go, 1u, __ATOMIC_ACQ_REL)) {
        return;
    }
    IOLog("K60-BAT27: released by K60DATA deploy point\n");
}

/* No-op stubs for iOS 16 K60Battery.cpp piggybacks (EPSS probe / sleep hook),
 * which live in separate iOS 16 translation units not linked on iOS 27. */
void k60_cpufreq_probe(void) {}
void k60_cpufreq_probe_late(void) {}
void k60_cpufreq_sample_stop(void) {}
void k60_platform_sleep_register(void) {}

} // extern "C"
