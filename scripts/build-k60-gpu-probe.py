#!/usr/bin/env python3
"""Build the A730 GMU-only probe against the current iOS 27 compile records."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import struct
import subprocess

C_SOURCES = [
    "AdrenoFirmware", "PongAdrenoHfi", "PongAdrenoGmu", "PongAdrenoSmmu",
    "PongAdrenoPower", "PongAdrenoClocks",
] + ["ArmSmmu4K/" + name for name in (
    "ArmSmmu4K", "ArmSmmu4KContext", "ArmSmmu4KProgram", "ArmSmmu4KStreams",
    "ArmSmmu4KAudit", "ArmSmmu4KLive", "ArmSmmu4KTableMemory",
)]

CP_C_SOURCES = ["PongAdrenoZap", "submit/AdrenoPM4"]
CP_CPP_SOURCES = ["PongAdrenoCp"] + ["submit/" + name for name in (
    "NativeAdrenoRing", "NativeAdrenoCpInit", "NativeAdrenoTimer", "NativeAdrenoIrq",
    "NativeAdrenoPwrup", "NativeAdrenoMemory", "NativeAdrenoSmmuMemory",
    "NativeAdrenoSmmuContext", "NativeAdrenoVm", "NativeAdrenoSubmit",
)]
CLIENT_CPP_SOURCES = ["PongAdrenoClient", "submit/NativeAdrenoUserClient", "submit/NativeAdrenoAccelerator"]

PROBE = r"""// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <IOKit/IOLib.h>
#include <kern/thread.h>
#include <pexpert/pexpert.h>
#if defined(K60_GPU_CP_PROBE)
#include "PongAdrenoCp.h"
#include "PongAdrenoZap.h"
#include "submit/AdrenoPM4.h"
extern "C" {
extern uint64_t gPhysBase, gPhysSize;
unsigned int pong_adreno_zap_reserved;
#if !defined(K60_GPU_CLIENT_STAGE)
volatile uint32_t native_adreno_wc_enabled = 1;
volatile uint32_t native_adreno_method_stats[20][4];
#endif
uint32_t pong_adreno_cp_irq_count(void);
}
#endif
extern "C" void pong_adreno_start_optional(void);
static void gpu_probe_worker(void *, wait_result_t) {
    // Touch initializes at +8 seconds and shares the same RPMh mutex.
    IOSleep(30000);
#if defined(K60_GPU_CP_PROBE)
    const uint64_t end = uint64_t(PongZapReservedPhysical) + PongZapReservedBytes;
    if (gPhysSize && gPhysBase <= UINT64_MAX - gPhysSize &&
        (end <= gPhysBase || gPhysBase + gPhysSize <= PongZapReservedPhysical))
        pong_adreno_zap_reserved = 1;
    printf("K60-GPU: CP probe ZAP reserved=%u RAM=0x%llx+0x%llx\n",
           pong_adreno_zap_reserved, gPhysBase, gPhysSize);
#else
    printf("K60-GPU: GMU-only probe, iOS27 source ABI, no accelerator publication\n");
#endif
    pong_adreno_start_optional();
    thread_terminate(current_thread());
    thread_block(THREAD_CONTINUE_NULL);
}
extern "C" void k60_gpu_probe_start(void) {
    unsigned requested = 0;
    if (!PE_parse_boot_argn("pong_adreno_start", &requested, sizeof(requested)) || requested != 1) return;
    static unsigned started;
    if (__atomic_exchange_n(&started, 1, __ATOMIC_ACQ_REL)) return;
    thread_t thread = THREAD_NULL;
    kern_return_t result = kernel_thread_start(gpu_probe_worker, nullptr, &thread);
    if (result == KERN_SUCCESS) thread_deallocate(thread);
    else printf("K60-GPU: thread start failed rc=%u\n", (unsigned)result);
}

#if defined(K60_GPU_CP_PROBE)
bool k60_gpu_validate_cp(PongCpBackend *backend) {
    if (!backend || !backend->healthy || !backend->healthy()) return false;
    // Retain the allocation on any uncertain completion or mapping failure.
    NativeAdrenoMemory *memory = new NativeAdrenoMemory;
    if (!memory) return false;
    uint64_t address = 0, handle = 0;
    IOReturn status = memory->allocate(4096, backend->output_bits, true, 4096);
    if (!status) status = memory->makeWriteCombined();
    if (!status) status = backend->vm->findAddress(0, 4096, 4096, &address);
    if (!status) status = backend->vm->map(memory, 0, address, 3, 0, 2, &handle);
    if (status) {
        memory->quarantine();
        printf("K60-GPU: CP test allocation/map failed rc=0x%x\n", (unsigned)status);
        return false;
    }
    volatile uint32_t *word = static_cast<volatile uint32_t *>(memory->mapping());
    const uint32_t irq_before = pong_adreno_cp_irq_count();
    uint32_t last_fence = 0;
    for (unsigned iteration = 0; iteration < 8; ++iteration) {
        const uint32_t expected = 0x73000000u | iteration;
        *word = 0;
        status = memory->publishForDevice(0, 4096, true);
        uint32_t commands[4] = {0, uint32_t(address), uint32_t(address >> 32), expected};
        uint32_t observed = 0;
        if (!status && AdrenoPM4Type7(0x3d, 3, commands) != AdrenoPM4Success)
            status = kIOReturnBadArgument;
        if (!status) status = backend->ring->submit(commands, 4, &last_fence);
        if (!status && backend->ring->wait(last_fence, &backend->clock, 500000, &observed) != NativeAdrenoRingFenceComplete)
            status = kIOReturnTimeout;
        if (!status) status = memory->acquireDeviceWrites(0, 4096);
        if (!status && (!backend->healthy() || *word != expected)) status = kIOReturnIOError;
        printf("K60-GPU: CP writeback n=%u rc=0x%x expected=0x%x actual=0x%x fence=%u observed=%u\n",
               iteration, (unsigned)status, expected, *word, last_fence, observed);
        if (status) {
            memory->quarantine();
            return false;
        }
    }
    const uint32_t irq_delta = pong_adreno_cp_irq_count() - irq_before;
    status = backend->vm->unmap(handle);
    if (!status) status = memory->release();
    if (status) {
        memory->quarantine();
        printf("K60-GPU: CP test cleanup failed rc=0x%x\n", (unsigned)status);
        return false;
    }
    delete memory;
    printf("K60-GPU: CP writeback/fence PASS count=8 last_fence=%u irq_delta=%u; rendering and Metal untested\n",
           last_fence, irq_delta);
#if defined(K60_GPU_CLIENT_STAGE)
    auto *uc = new NativeAdrenoUserClient;
    if (!uc) {
        printf("K60-GPU: UserClient IB1/fence FAIL alloc\n");
        return false;
    }
    IOReturn uc_rc = uc->open(NativeAdrenoAbiVersion, backend->vm, backend->submit, backend->ring, 32, backend->output_bits);
    if (!uc_rc) uc_rc = uc->setScope(0, 0x20000000ULL, 0x10000000ULL);
    if (!uc_rc) uc_rc = uc->attachTimer(backend->timer);
    if (!uc_rc) uc_rc = uc->attachStatus(backend->status);
    if (!uc_rc) uc_rc = uc->attachDeviceInfo(&backend->info);
    NativeAdrenoAbiParams params{};
    NativeAdrenoAbiDeviceInfo dev_info{};
    if (!uc_rc) uc_rc = uc->dispatch(NativeAdrenoMethodQuery, nullptr, 0, &params, sizeof(params), &backend->clock);
    if (!uc_rc) uc_rc = uc->dispatch(NativeAdrenoMethodGetDeviceInfo, nullptr, 0, &dev_info, sizeof(dev_info), &backend->clock);
    if (!uc_rc) {
        NativeAdrenoAbiPriority pr{0, 1};
        NativeAdrenoAbiNote nt{1, 1, {0xA7300002u}};
        uc_rc = uc->dispatch(NativeAdrenoMethodSetPriority, &pr, sizeof(pr), nullptr, 0, &backend->clock);
        if (!uc_rc) uc_rc = uc->dispatch(NativeAdrenoMethodNote, &nt, sizeof(nt), nullptr, 0, &backend->clock);
        if (!uc_rc && uc->dispatch(NativeAdrenoMethodSubmitManifest, nullptr, 0, nullptr, 0, &backend->clock) != kIOReturnUnsupported)
            uc_rc = kIOReturnIOError;
    }

    const uint64_t ib_iova = 0x20000000ULL;
    const uint64_t dst_iova = 0x20001000ULL;
    NativeAdrenoAbiBoAlloc alloc_req{4096, 12, 1};
    NativeAdrenoAbiBoAllocReply ib_reply{}, dst_reply{};
    NativeAdrenoAbiBoMapReply map_reply{};
    NativeAdrenoAbiBoCpuMapReply ib_cpu{}, dst_cpu{};
    if (!uc_rc) uc_rc = uc->allocBo(&alloc_req, &ib_reply);
    if (!uc_rc) uc_rc = uc->allocBo(&alloc_req, &dst_reply);
    if (!uc_rc) {
        NativeAdrenoAbiBoMap ib_map{ib_reply.handle, ib_iova, 1, 0, 2, 0};
        uc_rc = uc->mapBo(&ib_map, &map_reply);
    }
    if (!uc_rc) {
        NativeAdrenoAbiBoMap dst_map{dst_reply.handle, dst_iova, 3, 0, 2, 0};
        uc_rc = uc->mapBo(&dst_map, &map_reply);
    }
    if (!uc_rc) {
        NativeAdrenoAbiBoCpuMap req{ib_reply.handle};
        uc_rc = uc->cpuMap(&req, &ib_cpu);
    }
    if (!uc_rc) {
        NativeAdrenoAbiBoCpuMap req{dst_reply.handle};
        uc_rc = uc->cpuMap(&req, &dst_cpu);
    }
    NativeAdrenoMemory *ib_mem = (!uc_rc && ib_cpu.token) ? uc->memoryForToken(ib_cpu.token) : nullptr;
    NativeAdrenoMemory *dst_mem = (!uc_rc && dst_cpu.token) ? uc->memoryForToken(dst_cpu.token) : nullptr;
    if (!uc_rc && (!ib_mem || !dst_mem || !ib_mem->mapping() || !dst_mem->mapping()))
        uc_rc = kIOReturnNoMemory;

    uint32_t matched = 0;
    uint64_t uc_fence = 0;
    uint32_t uc_irq_delta = 0;
    if (!uc_rc) {
        volatile uint32_t *dst_words = static_cast<volatile uint32_t *>(dst_mem->mapping());
        for (unsigned i = 0; i < 4; ++i) dst_words[i] = 0;
        uc_rc = dst_mem->publishForDevice(0, 4096, true);

        uint32_t *ib_words = static_cast<uint32_t *>(ib_mem->mapping());
        for (unsigned i = 0; i < 4; ++i) {
            const uint64_t target = dst_iova + uint64_t(i) * 4ULL;
            uint32_t *pkt = &ib_words[i * 4];
            if (AdrenoPM4Type7(0x3d, 3, pkt) != AdrenoPM4Success) {
                uc_rc = kIOReturnBadArgument;
                break;
            }
            pkt[1] = uint32_t(target);
            pkt[2] = uint32_t(target >> 32);
            pkt[3] = 0xAABB0001u + i;
        }
        if (!uc_rc) uc_rc = ib_mem->publishForDevice(0, 4096, false);
        if (!uc_rc) {
            backend->ring->requestContextReset();
            const uint32_t ib_irq_before = pong_adreno_cp_irq_count();
            NativeAdrenoAbiSubmitLegacy sub{};
            sub.buffer_count = 1;
            sub.queue = 0;
            sub.buffers[0] = {ib_reply.handle, ib_iova, 16u * 4u};
            NativeAdrenoAbiSubmitReply sub_reply{};
            uc_rc = uc->submitWire(&sub, sizeof(sub), &sub_reply, &backend->clock);
            if (!uc_rc) {
                uc_fence = sub_reply.fence;
                NativeAdrenoAbiWaitFence wf{uc_fence, 500000000ULL};
                uc_rc = uc->waitFence(&wf, &backend->clock);
            }
            uc_irq_delta = pong_adreno_cp_irq_count() - ib_irq_before;
            if (!uc_rc) uc_rc = dst_mem->acquireDeviceWrites(0, 4096);
            if (!uc_rc && backend->healthy()) {
                for (unsigned i = 0; i < 4; ++i) {
                    if (dst_words[i] == (0xAABB0001u + i)) ++matched;
                }
                if (matched != 4) uc_rc = kIOReturnIOError;
            } else if (!uc_rc) {
                uc_rc = kIOReturnIOError;
            }
        }
    }
    if (ib_cpu.token) {
        NativeAdrenoAbiBoCpuUnmap u{ib_reply.handle, ib_cpu.token, 0};
        (void)uc->cpuUnmap(&u);
    }
    if (dst_cpu.token) {
        NativeAdrenoAbiBoCpuUnmap u{dst_reply.handle, dst_cpu.token, 0};
        (void)uc->cpuUnmap(&u);
    }
    const IOReturn rel_rc = uc->releaseAll(&backend->clock, 500000);
    if (!rel_rc) delete uc;
    if (uc_rc || rel_rc || matched != 4) {
        printf("K60-GPU: UserClient IB1/fence FAIL rc=0x%x rel=0x%x words=%u/4 fence=%llu irq_delta=%u\n",
               (unsigned)uc_rc, (unsigned)rel_rc, matched, (unsigned long long)uc_fence, uc_irq_delta);
        return false;
    }
    printf("K60-GPU: UserClient IB1/fence PASS fence=%llu irq_delta=%u words=4/4\n",
           (unsigned long long)uc_fence, uc_irq_delta);

    // Step-1 closure: A730 2D hardware clear (64x64 RGBA8888) + 2D copy + full pixel readback.
    auto emit_t4 = [](uint32_t *&p, uint32_t reg, const uint32_t *vals, uint32_t count) -> bool {
        if (AdrenoPM4Type4(reg, count, p) != AdrenoPM4Success) return false;
        for (uint32_t i = 0; i < count; ++i) p[1 + i] = vals[i];
        p += 1 + count;
        return true;
    };
    auto emit_t4_1 = [&](uint32_t *&p, uint32_t reg, uint32_t val) -> bool {
        return emit_t4(p, reg, &val, 1);
    };
    auto emit_t7 = [](uint32_t *&p, uint32_t op, const uint32_t *vals, uint32_t count) -> bool {
        if (AdrenoPM4Type7(op, count, p) != AdrenoPM4Success) return false;
        for (uint32_t i = 0; i < count; ++i) p[1 + i] = vals[i];
        p += 1 + count;
        return true;
    };
    auto emit_t7_1 = [&](uint32_t *&p, uint32_t op, uint32_t val) -> bool {
        return emit_t7(p, op, &val, 1);
    };

    constexpr uint32_t kW = 64, kH = 64, kPixels = kW * kH;
    constexpr uint32_t kPitch = kW * 4, kSurfBytes = kPitch * kH;
    constexpr uint32_t kFmtRgba8 = 48u; // FMT6_8_8_8_8_UNORM
    constexpr uint32_t kClearColor = 0xFF332211u;
    constexpr uint64_t kIb2Iova = 0x20002000ULL;
    constexpr uint64_t kSrcIova = 0x20010000ULL;
    constexpr uint64_t kDstIova = 0x20020000ULL;
    const unsigned marker_idx[5] = {0u, 63u, 63u * kW, 63u * kW + 63u, 32u * kW + 32u};
    const uint32_t marker_val[5] = {0xFF102030u, 0xFF405060u, 0xFF708090u, 0xFFA0B0C0u, 0xFFD0E0F0u};

    auto *uc2 = new NativeAdrenoUserClient;
    if (!uc2) {
        printf("K60-GPU: A730 2D FAIL alloc uc2\n");
        return false;
    }
    IOReturn rc2 = uc2->open(NativeAdrenoAbiVersion, backend->vm, backend->submit, backend->ring, 32, backend->output_bits);
    if (!rc2) rc2 = uc2->setScope(0, 0x20000000ULL, 0x10000000ULL);
    if (!rc2) rc2 = uc2->attachTimer(backend->timer);
    if (!rc2) rc2 = uc2->attachStatus(backend->status);
    if (!rc2) rc2 = uc2->attachDeviceInfo(&backend->info);

    NativeAdrenoAbiBoAlloc ib2_req{4096, 12, 1};
    NativeAdrenoAbiBoAlloc surf_req{kSurfBytes, 12, 1};
    NativeAdrenoAbiBoAllocReply ib2_bo{}, src_bo{}, dst_bo{};
    NativeAdrenoAbiBoMapReply mr{};
    NativeAdrenoAbiBoCpuMapReply ib2_cpu{}, src_cpu{}, dst2_cpu{};
    if (!rc2) rc2 = uc2->allocBo(&ib2_req, &ib2_bo);
    if (!rc2) rc2 = uc2->allocBo(&surf_req, &src_bo);
    if (!rc2) rc2 = uc2->allocBo(&surf_req, &dst_bo);
    if (!rc2) { NativeAdrenoAbiBoMap m{ib2_bo.handle, kIb2Iova, 1, 0, 2, 0}; rc2 = uc2->mapBo(&m, &mr); }
    if (!rc2) { NativeAdrenoAbiBoMap m{src_bo.handle, kSrcIova, 3, 0, 2, 0}; rc2 = uc2->mapBo(&m, &mr); }
    if (!rc2) { NativeAdrenoAbiBoMap m{dst_bo.handle, kDstIova, 3, 0, 2, 0}; rc2 = uc2->mapBo(&m, &mr); }
    if (!rc2) { NativeAdrenoAbiBoCpuMap q{ib2_bo.handle}; rc2 = uc2->cpuMap(&q, &ib2_cpu); }
    if (!rc2) { NativeAdrenoAbiBoCpuMap q{src_bo.handle}; rc2 = uc2->cpuMap(&q, &src_cpu); }
    if (!rc2) { NativeAdrenoAbiBoCpuMap q{dst_bo.handle}; rc2 = uc2->cpuMap(&q, &dst2_cpu); }

    NativeAdrenoMemory *ib2_mem = (!rc2 && ib2_cpu.token) ? uc2->memoryForToken(ib2_cpu.token) : nullptr;
    NativeAdrenoMemory *src_mem = (!rc2 && src_cpu.token) ? uc2->memoryForToken(src_cpu.token) : nullptr;
    NativeAdrenoMemory *dst2_mem = (!rc2 && dst2_cpu.token) ? uc2->memoryForToken(dst2_cpu.token) : nullptr;
    if (!rc2 && (!ib2_mem || !src_mem || !dst2_mem || !ib2_mem->mapping() || !src_mem->mapping() || !dst2_mem->mapping()))
        rc2 = kIOReturnNoMemory;

    bool clear_ok = false, copy_ok = false;
    uint32_t clear_match = 0, copy_match = 0, marker_match = 0;
    uint64_t clear_fence = 0, copy_fence = 0;
    uint32_t clear_irq = 0, copy_irq = 0;

    auto submit_ib2 = [&](uint32_t dwords, uint64_t *out_fence, uint32_t *out_irq) -> IOReturn {
        IOReturn s = ib2_mem->publishForDevice(0, 4096, false);
        if (s) return s;
        const uint32_t iq0 = pong_adreno_cp_irq_count();
        NativeAdrenoAbiSubmitLegacy sub{};
        sub.buffer_count = 1;
        sub.queue = 0;
        sub.buffers[0] = {ib2_bo.handle, kIb2Iova, uint64_t(dwords) * 4ULL};
        NativeAdrenoAbiSubmitReply rep{};
        s = uc2->submitWire(&sub, sizeof(sub), &rep, &backend->clock);
        if (!s) {
            *out_fence = rep.fence;
            NativeAdrenoAbiWaitFence wf{rep.fence, 500000000ULL};
            s = uc2->waitFence(&wf, &backend->clock);
        }
        *out_irq = pong_adreno_cp_irq_count() - iq0;
        return s;
    };

    if (!rc2) {
        volatile uint32_t *src_px = static_cast<volatile uint32_t *>(src_mem->mapping());
        volatile uint32_t *dst_px = static_cast<volatile uint32_t *>(dst2_mem->mapping());
        for (uint32_t i = 0; i < kPixels; ++i) { src_px[i] = 0x55AA55AAu; dst_px[i] = 0; }
        rc2 = src_mem->publishForDevice(0, kSurfBytes, true);
        if (!rc2) rc2 = dst2_mem->publishForDevice(0, kSurfBytes, true);

        // Pass 1: A730 2D solid color clear -> src_bo (64x64 RGBA8888 = 0xFF332211)
        uint32_t *base = static_cast<uint32_t *>(ib2_mem->mapping());
        uint32_t *p = base;
        const uint32_t clear_blt = (1u << 7) | (kFmtRgba8 << 8) | (0xfu << 20);
        const uint32_t clear_vals[4] = {0x11u, 0x22u, 0x33u, 0xFFu};
        const uint32_t dst_base[2] = {uint32_t(kSrcIova), uint32_t(kSrcIova >> 32)};
        bool ok = true;
        ok = ok && emit_t7_1(p, 0x17u, 0x80000001u);               // CP_THREAD_CONTROL SYNC|BR
        ok = ok && emit_t7(p, 0x26u, nullptr, 0);                  // CP_WAIT_FOR_IDLE
        ok = ok && emit_t7_1(p, 0x65u, 12u);                       // CP_SET_MARKER RM6_BLIT2DSCALE
        ok = ok && emit_t4_1(p, 0x88e5u, 0u);                      // RB_CCU_CACHE_CNTL (SYSMEM full)
        ok = ok && emit_t4_1(p, 0x8e04u, 0u);                      // RB_DBG_ECO_CNTL
        ok = ok && emit_t4_1(p, 0x8c01u, 0u);                      // RB_A2D_PIXEL_CNTL (disabled)
        ok = ok && emit_t4_1(p, 0x8c00u, clear_blt);               // RB_A2D_BLT_CNTL (solid clear)
        ok = ok && emit_t4_1(p, 0x8400u, clear_blt);               // GRAS_A2D_BLT_CNTL
        ok = ok && emit_t4_1(p, 0xb2d2u, 1u << 29);                // TPL1_A2D_BLT_CNTL (TEX_2D)
        ok = ok && emit_t4_1(p, 0xa9bfu, (kFmtRgba8 << 3) | (0xfu << 12)); // SP_A2D_OUTPUT_INFO
        ok = ok && emit_t4_1(p, 0x8c17u, kFmtRgba8);               // RB_A2D_DEST_BUFFER_INFO
        ok = ok && emit_t4(p, 0x8c18u, dst_base, 2);               // RB_A2D_DEST_BUFFER_BASE
        ok = ok && emit_t4_1(p, 0x8c1au, kPitch >> 6);             // RB_A2D_DEST_BUFFER_PITCH (64B units)
        ok = ok && emit_t4_1(p, 0x8c34u, 0u);                      // RB_A2D_DEST_BUFFER_ARRAY_PITCH
        ok = ok && emit_t4(p, 0x8c2cu, clear_vals, 4);             // RB_A2D_CLEAR_COLOR_DW0..3
        ok = ok && emit_t4_1(p, 0x8405u, 0u);                      // GRAS_A2D_DEST_TL (0,0)
        ok = ok && emit_t4_1(p, 0x8406u, (kW - 1) | ((kH - 1) << 16)); // GRAS_A2D_DEST_BR (63,63)
        ok = ok && emit_t7_1(p, 0x2cu, 3u);                        // CP_BLIT BLIT_OP_SCALE
        ok = ok && emit_t7_1(p, 0x46u, 29u);                       // PC_CCU_FLUSH_COLOR_TS
        ok = ok && emit_t7_1(p, 0x46u, 0x32u);                     // CACHE_FLUSH7
        ok = ok && emit_t7_1(p, 0x46u, 25u);                       // PC_CCU_INVALIDATE_COLOR
        ok = ok && emit_t7_1(p, 0x46u, 0x33u);                     // CACHE_INVALIDATE7
        ok = ok && emit_t7(p, 0x26u, nullptr, 0);                  // CP_WAIT_FOR_IDLE
        if (!ok) rc2 = kIOReturnBadArgument;
        if (!rc2) {
            backend->ring->requestContextReset();
            rc2 = submit_ib2(uint32_t(p - base), &clear_fence, &clear_irq);
        }
        if (!rc2) rc2 = src_mem->acquireDeviceWrites(0, kSurfBytes);
        if (!rc2 && backend->healthy()) {
            uint32_t first_bad_idx = kPixels, first_bad_val = 0;
            for (uint32_t i = 0; i < kPixels; ++i) {
                if (src_px[i] == kClearColor) ++clear_match;
                else if (first_bad_idx == kPixels) { first_bad_idx = i; first_bad_val = src_px[i]; }
            }
            clear_ok = (clear_match == kPixels);
            if (!clear_ok) {
                printf("K60-GPU: A730 2D clear FAIL pixels=%u/%u first_bad[%u]=0x%x expected=0x%x px0..3=0x%x,0x%x,0x%x,0x%x fence=%llu irq=%u\n",
                       clear_match, kPixels, first_bad_idx, first_bad_val, kClearColor,
                       src_px[0], src_px[1], src_px[2], src_px[3],
                       (unsigned long long)clear_fence, clear_irq);
            } else {
                printf("K60-GPU: A730 2D clear PASS 64x64 pixels=%u/%u color=0x%x fence=%llu irq_delta=%u\n",
                       clear_match, kPixels, kClearColor, (unsigned long long)clear_fence, clear_irq);
            }
        } else {
            printf("K60-GPU: A730 2D clear FAIL rc=0x%x healthy=%u fence=%llu irq=%u\n",
                   (unsigned)rc2, backend->healthy() ? 1u : 0u, (unsigned long long)clear_fence, clear_irq);
        }

        // Pass 2: A730 2D copy src_bo -> dst_bo (with 5 unique marker pixels so copy cannot be confused with clear)
        if (!rc2 && clear_ok) {
            for (unsigned m = 0; m < 5; ++m) src_px[marker_idx[m]] = marker_val[m];
            for (uint32_t i = 0; i < kPixels; ++i) dst_px[i] = 0x12345678u;
            rc2 = src_mem->publishForDevice(0, kSurfBytes, true);
            if (!rc2) rc2 = dst2_mem->publishForDevice(0, kSurfBytes, true);

            p = base;
            const uint32_t copy_blt = (kFmtRgba8 << 8) | (0xfu << 20);
            const uint32_t src_base[2] = {uint32_t(kSrcIova), uint32_t(kSrcIova >> 32)};
            const uint32_t dst2_base[2] = {uint32_t(kDstIova), uint32_t(kDstIova >> 32)};
            ok = true;
            ok = ok && emit_t7_1(p, 0x17u, 0x80000001u);               // CP_THREAD_CONTROL SYNC|BR
            ok = ok && emit_t7(p, 0x26u, nullptr, 0);                  // CP_WAIT_FOR_IDLE
            ok = ok && emit_t7_1(p, 0x65u, 12u);                       // CP_SET_MARKER RM6_BLIT2DSCALE
            ok = ok && emit_t4_1(p, 0x88e5u, 0u);                      // RB_CCU_CACHE_CNTL (SYSMEM full)
            ok = ok && emit_t4_1(p, 0x8e04u, 0u);                      // RB_DBG_ECO_CNTL
            ok = ok && emit_t4_1(p, 0x8c01u, 0u);                      // RB_A2D_PIXEL_CNTL (disabled)
            ok = ok && emit_t4_1(p, 0x8c00u, copy_blt);                // RB_A2D_BLT_CNTL (copy)
            ok = ok && emit_t4_1(p, 0x8400u, copy_blt);                // GRAS_A2D_BLT_CNTL
            ok = ok && emit_t4_1(p, 0xb2d2u, 1u << 29);                // TPL1_A2D_BLT_CNTL (TEX_2D)
            ok = ok && emit_t4_1(p, 0xa9bfu, (kFmtRgba8 << 3) | (0xfu << 12)); // SP_A2D_OUTPUT_INFO
            ok = ok && emit_t4_1(p, 0xb2c0u, kFmtRgba8 | (1u << 20) | (1u << 22)); // TPL1_A2D_SRC_TEXTURE_INFO
            ok = ok && emit_t4_1(p, 0xb2c1u, kW | (kH << 15));         // TPL1_A2D_SRC_TEXTURE_SIZE
            ok = ok && emit_t4(p, 0xb2c2u, src_base, 2);               // TPL1_A2D_SRC_TEXTURE_BASE
            ok = ok && emit_t4_1(p, 0xb2c4u, kPitch << 3);             // TPL1_A2D_SRC_TEXTURE_PITCH (bytes << 3)
            ok = ok && emit_t4_1(p, 0x8c17u, kFmtRgba8);               // RB_A2D_DEST_BUFFER_INFO
            ok = ok && emit_t4(p, 0x8c18u, dst2_base, 2);              // RB_A2D_DEST_BUFFER_BASE
            ok = ok && emit_t4_1(p, 0x8c1au, kPitch >> 6);             // RB_A2D_DEST_BUFFER_PITCH (64B units)
            ok = ok && emit_t4_1(p, 0x8c34u, 0u);                      // RB_A2D_DEST_BUFFER_ARRAY_PITCH
            ok = ok && emit_t4_1(p, 0x8405u, 0u);                      // GRAS_A2D_DEST_TL (0,0)
            ok = ok && emit_t4_1(p, 0x8406u, (kW - 1) | ((kH - 1) << 16)); // GRAS_A2D_DEST_BR (63,63)
            ok = ok && emit_t4_1(p, 0x8401u, 0u);                      // GRAS_A2D_SRC_XMIN
            ok = ok && emit_t4_1(p, 0x8402u, (kW - 1) << 8);           // GRAS_A2D_SRC_XMAX
            ok = ok && emit_t4_1(p, 0x8403u, 0u);                      // GRAS_A2D_SRC_YMIN
            ok = ok && emit_t4_1(p, 0x8404u, (kH - 1) << 8);           // GRAS_A2D_SRC_YMAX
            ok = ok && emit_t7_1(p, 0x2cu, 3u);                        // CP_BLIT BLIT_OP_SCALE
            ok = ok && emit_t7_1(p, 0x46u, 29u);                       // PC_CCU_FLUSH_COLOR_TS
            ok = ok && emit_t7_1(p, 0x46u, 0x32u);                     // CACHE_FLUSH7
            ok = ok && emit_t7_1(p, 0x46u, 25u);                       // PC_CCU_INVALIDATE_COLOR
            ok = ok && emit_t7_1(p, 0x46u, 0x33u);                     // CACHE_INVALIDATE7
            ok = ok && emit_t7(p, 0x26u, nullptr, 0);                  // CP_WAIT_FOR_IDLE
            if (!ok) rc2 = kIOReturnBadArgument;
            if (!rc2) rc2 = submit_ib2(uint32_t(p - base), &copy_fence, &copy_irq);
            if (!rc2) rc2 = dst2_mem->acquireDeviceWrites(0, kSurfBytes);
            if (!rc2 && backend->healthy()) {
                uint32_t first_bad_idx = kPixels, first_bad_val = 0, first_bad_exp = 0;
                for (uint32_t i = 0; i < kPixels; ++i) {
                    const uint32_t exp = src_px[i];
                    if (dst_px[i] == exp) ++copy_match;
                    else if (first_bad_idx == kPixels) {
                        first_bad_idx = i; first_bad_val = dst_px[i]; first_bad_exp = exp;
                    }
                }
                for (unsigned m = 0; m < 5; ++m) {
                    if (dst_px[marker_idx[m]] == marker_val[m]) ++marker_match;
                }
                copy_ok = (copy_match == kPixels && marker_match == 5);
                if (!copy_ok) {
                    printf("K60-GPU: A730 2D copy FAIL pixels=%u/%u markers=%u/5 first_bad[%u]=0x%x expected=0x%x px0..3=0x%x,0x%x,0x%x,0x%x fence=%llu irq=%u\n",
                           copy_match, kPixels, marker_match, first_bad_idx, first_bad_val, first_bad_exp,
                           dst_px[0], dst_px[1], dst_px[2], dst_px[3],
                           (unsigned long long)copy_fence, copy_irq);
                } else {
                    printf("K60-GPU: A730 2D copy PASS 64x64 pixels=%u/%u markers=5/5 fence=%llu irq_delta=%u\n",
                           copy_match, kPixels, (unsigned long long)copy_fence, copy_irq);
                }
            } else {
                printf("K60-GPU: A730 2D copy FAIL rc=0x%x healthy=%u fence=%llu irq=%u\n",
                       (unsigned)rc2, backend->healthy() ? 1u : 0u, (unsigned long long)copy_fence, copy_irq);
            }
        }
    } else {
        printf("K60-GPU: A730 2D setup FAIL rc=0x%x\n", (unsigned)rc2);
    }

    if (ib2_cpu.token) { NativeAdrenoAbiBoCpuUnmap u{ib2_bo.handle, ib2_cpu.token, 0}; (void)uc2->cpuUnmap(&u); }
    if (src_cpu.token) { NativeAdrenoAbiBoCpuUnmap u{src_bo.handle, src_cpu.token, 0}; (void)uc2->cpuUnmap(&u); }
    if (dst2_cpu.token) { NativeAdrenoAbiBoCpuUnmap u{dst_bo.handle, dst2_cpu.token, 0}; (void)uc2->cpuUnmap(&u); }
    const IOReturn rel2 = uc2->releaseAll(&backend->clock, 500000);
    if (!rel2) delete uc2;
    if (rc2 || rel2 || !clear_ok || !copy_ok) {
        printf("K60-GPU: STEP1 A730 2D FAIL rc=0x%x rel=0x%x clear=%u copy=%u\n",
               (unsigned)rc2, (unsigned)rel2, clear_ok ? 1u : 0u, copy_ok ? 1u : 0u);
        return false;
    }
    printf("K60-GPU: STEP1 COMPLETE clear+copy+readback+IRQ PASS (64x64 RGBA8888, 4096 px)\n");
#endif
    return true;
}
#endif
"""

def defer_mod_init(obj_path: Path, section_name: bytes = b"__k60_disp_init") -> None:
    raw_obj = bytearray(obj_path.read_bytes())
    magic, _, _, _, ncmds, _ = struct.unpack_from("<6I", raw_obj, 0)
    if magic != 0xfeedfacf:
        raise SystemExit(f"Unexpected Mach-O magic {hex(magic)} in {obj_path}")
    padded = section_name.ljust(16, b"\x00")
    off = 32
    renamed = 0
    for _ in range(ncmds):
        cmd, cmdsz = struct.unpack_from("<II", raw_obj, off)
        if cmd == 0x19:  # LC_SEGMENT_64
            nsects = struct.unpack_from("<I", raw_obj, off + 64)[0]
            soff = off + 72
            for _ in range(nsects):
                secname = bytes(raw_obj[soff:soff + 16]).split(b"\x00", 1)[0]
                if secname == b"__mod_init_func":
                    raw_obj[soff:soff + 16] = padded
                    raw_obj[soff + 16:soff + 32] = b"__DATA\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
                    struct.pack_into("<I", raw_obj, soff + 64, 0)
                    renamed += 1
                soff += 80
        off += cmdsz
    if renamed != 1:
        raise SystemExit(f"Expected 1 __mod_init_func section in {obj_path.name}, found {renamed}")
    obj_path.write_bytes(raw_obj)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tree", type=Path, required=True)
    parser.add_argument("--stage", choices=("gmu", "cp", "client"), default="gmu")
    parser.add_argument("--check-only", action="store_true",
                        help="compile hardware sources without firmware or a linkable archive")
    parser.add_argument("--source", type=Path,
                        default=Path("/opt/k60/project/repos/UniXNU-mondrian"))
    parser.add_argument("--firmware", type=Path,
                        default=Path(os.environ.get("K60_GPU_FIRMWARE_DIR",
                                                    "/opt/k60/project/build/firmware/k60-gpu")))
    args = parser.parse_args()
    tree = args.tree.resolve()
    source = args.source.resolve() / "drivers/PongAdreno"
    firmware = args.firmware / "gmu_gen70000.bin"
    out_dir = {"gmu": "build/k60-gpu-probe", "cp": "build/k60-gpu-probe-cp",
               "client": "build/k60-gpu-probe-client"}[args.stage]
    out = tree / out_dir
    out.mkdir(parents=True, exist_ok=True)
    (out / "libK60GpuProbe.a").unlink(missing_ok=True)
    for obj in out.glob("*.o"):
        obj.unlink()
    spec = importlib.util.spec_from_file_location("k60_input_builder", tree / "scripts/build-k60-input-archive.py")
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    record = "build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/iokit/DEVELOPMENT/IOCommandGate.cpo.json"
    extra = ["-I", str(source), "-I", str(source / "ArmSmmu4K"),
             "-I", str(source / "submit"), "-DK60_GPU_HW_ONLY=1",
             "-DK60_GPU_GMU_ONLY=1" if args.stage == "gmu" else "-DK60_GPU_CP_PROBE=1"]
    if args.stage == "client":
        extra.append("-DK60_GPU_CLIENT_STAGE=1")
    extra.extend(["-Wno-unused-function", "-Wno-deprecated-declarations"])
    env = dict(os.environ)
    inputs = {}
    need_cp = args.stage in ("cp", "client")
    for name in C_SOURCES + (CP_C_SOURCES if need_cp else []):
        src = source / (name + ".c")
        helper.compile_record(tree, src, out / (Path(name).name + ".o"),
                              record, env, extra, c_mode=True)
        inputs[str(src)] = hashlib.sha256(src.read_bytes()).hexdigest()
    cpp_list = ["PongAdrenoPlatform", "submit/NativeAdrenoCpu"] + (CP_CPP_SOURCES if need_cp else []) + (CLIENT_CPP_SOURCES if args.stage == "client" else [])
    for name in cpp_list:
        src = source / (name + ".cpp")
        obj = out / (Path(name).name + ".o")
        helper.compile_record(tree, src, obj, record, env, extra)
        inputs[str(src)] = hashlib.sha256(src.read_bytes()).hexdigest()
    if args.stage == "client":
        defer_mod_init(out / "PongAdrenoClient.o", b"__k60_disp_init")
        defer_mod_init(out / "NativeAdrenoAccelerator.o", b"__k60_gpu_init")
        gpu_abi = args.source.resolve() / "kits/mondrian/gpu-abi"
        for name in ("gpu-accel-bindings", "gpu-accel-addresses"):
            src = gpu_abi / (name + ".S")
            if not src.is_file():
                raise SystemExit(f"Missing GPU ABI assembly: {src}")
            obj = out / (name + ".o")
            subprocess.run(["clang", "-target", "arm64e-apple-ios27.0", "-c", str(src), "-o", str(obj)],
                           env=env, check=True)
        metal_dir = Path(os.environ.get("K60_METAL_BUNDLE_DIR", "/opt/k60/build/metal-ios27/NativeAdrenoMetal.bundle"))
        metal_req = [
            ("k60_m27_plist", metal_dir / "Info.plist"),
            ("k60_m27_plugin", metal_dir / "NativeAdrenoMetal"),
        ]
        metal_opt = [
            ("k60_m27_bridge", metal_dir / "PongMetalBridge.dylib"),
            ("k60_m27_turnip", metal_dir / "libvulkan_freedreno.dylib"),
        ]
        metal_files = list(metal_req) + [(s, p) for s, p in metal_opt if p.is_file()]
        fps_dir = Path("/opt/k60/build/fpsbench-ios27/K60FpsBench.app")
        fps_files = [
            ("k60_fps_plist", fps_dir / "Info.plist"),
            ("k60_fps_bin", fps_dir / "K60FpsBench"),
            ("k60_fps_icon", fps_dir / "AppIcon.png"),
        ]
        if all(p.is_file() for _, p in fps_files):
            metal_files.extend(fps_files)
        bt_dir = Path(os.environ.get("K60_BT_STAGE2_DIR", "/opt/k60/build/bt-ios27/userland-stage2"))
        bt_files = [
            ("k60_bt_type0", bt_dir / "bluetooth-lib/QcaBTType0.dylib"),
            ("k60_bt_bluetool", bt_dir / "bluetooth-bin/BlueTool"),
            ("k60_bt_daemon", bt_dir / "bluetooth-bin/bluetoothd"),
            ("k60_bt_runtime", bt_dir / "bluetooth-bin/QcaBluetooth.runtime"),
            ("k60_bt_xpc_plist", bt_dir / "xpc/launchd.plist"),
            ("k60_bt_xpc_sig", bt_dir / "xpc/launchd.plist.sig"),
        ]
        if all(p.is_file() for _, p in bt_files):
            metal_files.extend(bt_files)
        if all(p.is_file() for _, p in metal_req):
            lines = [".section __KLDDATA,__k60s2\n"]
            for sym, path in metal_files:
                lines.append(
                    ".p2align 4\n"
                    f".globl _{sym}_bin\n"
                    f"_{sym}_bin:\n"
                    f' .incbin "{path}"\n'
                    f".globl _{sym}_len\n"
                    ".p2align 3\n"
                    f"_{sym}_len:\n"
                    f" .quad {path.stat().st_size}\n"
                )
            present_syms = {s for s, _ in metal_files}
            for sym, _ in metal_opt:
                if sym not in present_syms:
                    lines.append(
                        ".p2align 3\n"
                        f".globl _{sym}_bin\n"
                        f"_{sym}_bin:\n"
                        ".byte 0\n"
                        f".globl _{sym}_len\n"
                        ".p2align 3\n"
                        f"_{sym}_len:\n"
                        ".quad 0\n"
                    )
            blob_s = out / "k60_step2_blobs.S"
            blob_s.write_text("".join(lines))
            subprocess.run(["clang", "-target", "arm64e-apple-ios27.0", "-c", str(blob_s),
                            "-o", str(out / "k60_step2_blobs.o")], env=env, check=True)
        else:
            staged_dir = Path("/opt/k60/build/turnip-ios27/staged")
            smoke_bin = staged_dir / "gpu-step2-smoke"
            turnip_bin = staged_dir / "libvulkan_freedreno.dylib"
            if smoke_bin.is_file() and turnip_bin.is_file():
                blob_s = out / "k60_step2_blobs.S"
                blob_s.write_text(
                    ".section __KLDDATA,__k60s2\n"
                    ".p2align 4\n"
                    ".globl _k60_step2_smoke_bin\n"
                    "_k60_step2_smoke_bin:\n"
                    f' .incbin "{smoke_bin}"\n'
                    ".globl _k60_step2_smoke_len\n"
                    ".p2align 3\n"
                    "_k60_step2_smoke_len:\n"
                    f" .quad {smoke_bin.stat().st_size}\n"
                    ".p2align 4\n"
                    ".globl _k60_step2_turnip_bin\n"
                    "_k60_step2_turnip_bin:\n"
                    f' .incbin "{turnip_bin}"\n'
                    ".globl _k60_step2_turnip_len\n"
                    ".p2align 3\n"
                    "_k60_step2_turnip_len:\n"
                    f" .quad {turnip_bin.stat().st_size}\n"
                )
                subprocess.run(["clang", "-target", "arm64e-apple-ios27.0", "-c", str(blob_s),
                                "-o", str(out / "k60_step2_blobs.o")], env=env, check=True)
    if args.check_only:
        print("K60 GPU source-ABI compilation passed; firmware and hardware untested")
        return
    blobs = [("PongAdrenoGmuFirmware", "gmu_gen70000.bin")]
    if need_cp:
        blobs += [("PongAdrenoSqeFirmware", "a730_sqe.fw"),
                  ("PongAdrenoZapMdt", "a730_zap.mdt"),
                  ("PongAdrenoZapCode", "a730_zap.b01"),
                  ("PongAdrenoZapSignature", "a730_zap.b02")]
    generated = out / "PongAdrenoFirmware.generated.c"
    embedded = ["#include <stddef.h>\n#include <stdint.h>\n"]
    firmware_report = {}
    for symbol, name in blobs:
        data = (args.firmware / name).read_bytes()
        if not data:
            raise SystemExit("Empty firmware: " + name)
        embedded.append("const uint8_t " + symbol + "[] = {" +
                        ",".join(str(value) for value in data) + "};\n")
        embedded.append("const size_t " + symbol + "Bytes = sizeof(" + symbol + ");\n")
        firmware_report[name] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    generated.write_text("".join(embedded))
    helper.compile_record(tree, generated, out / "PongAdrenoFirmware.o", record, env, extra, c_mode=True)
    probe = out / "K60GpuProbe.cpp"
    probe.write_text(PROBE)
    helper.compile_record(tree, probe, out / "K60GpuProbe.o", record, env, extra)
    objects = sorted(out.glob("*.o"))
    archive = out / "libK60GpuProbe.a"
    archive.unlink(missing_ok=True)
    subprocess.run(["llvm-ar", "rcs", str(archive), *map(str, objects)], check=True)
    report = {
        "mode": args.stage, "target": "arm64e-apple-ios27",
        "firmware_directory": str(args.firmware),
        "firmware": firmware_report,
        "source_sha256": inputs,
        "archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        "objects": [str(obj) for obj in objects],
        "hardware_validated": False,
    }
    (out / "build-report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(archive)

if __name__ == "__main__":
    main()
