// SPDX-License-Identifier: BSD-2-Clause-Patent
/*
 * Minimal K60 DSI0 DCS command writer for the iOS 27 backlight service.
 *
 * This is the transport half of drivers/PongAdreno/PongDsiPanel.cpp, which was
 * validated on the same board (brightness-19: slider changed DBV 0x4..0xfff).
 * K60 has no backlight IC; the panel's brightness is DSI DCS 0x51 (online
 * 12-bit DBV, two bytes high first).  The iOS 27 display path uses
 * GopFramebuffer + IOMobileFramebufferLegacy, so the old PongDsiPanel code is
 * not built.  Here we keep only the command FIFO transport: no panel bring-up
 * (the firmware GOP has already lit the panel), no 120 Hz timing switch, and no
 * clock/power changes.  If the DSI0 controller is not a running command-mode
 * DSI 2.x controller we leave the panel untouched and report that state.
 */
#include <IOKit/IOLib.h>
#include <IOKit/IOBufferMemoryDescriptor.h>
#include <IOKit/IOMemoryDescriptor.h>
#include <libkern/libkern.h>
#include <stdint.h>

namespace {

enum : uint32_t {
    DsiPa = 0x0ae94000u,
    DsiLen = 0x400,
    DsiHwVersion = 0x000,
    DsiCtrl = 0x004,
    DsiStatus = 0x008,
    DsiCmdDmaCtrl = 0x03c,
    DsiDmaCmdLength = 0x04c,
    DsiTrigCtrl = 0x084,
    DsiCmdDmaSwTrigger = 0x090,
    DsiIntCtrl = 0x110,
    DsiTpgCtrl = 0x15c,
    DsiTpgCmdDmaInitVal = 0x17c,
    DsiTpgDmaFifoReset = 0x1ec,
};

constexpr uint32_t DsiDmaBusy = 1u << 1;
constexpr uint32_t DsiMdpBusy = 1u << 2;
constexpr uint32_t DsiIntDmaDone = 1u << 0;
constexpr uint32_t DsiIntEnableBits = 0xaaaaaaaau;
constexpr uint32_t DsiTpgFifoOn = 3u << 16 | 1u << 2 | 1u << 1;
constexpr uint32_t DsiTrigSw = 4u;
constexpr uint32_t DsiMaxPayload = 60;

vm_offset_t gMap;
IOMemoryDescriptor *gDesc;
IOMemoryMap *gMapObj;
unsigned gFailures;
uint32_t gLastDbv;
bool gAttempted;
bool gReady;

inline uint32_t dsi_rd(uint32_t off)
{
    return *(volatile uint32_t *)(gMap + off);
}

inline void dsi_wr(uint32_t off, uint32_t v)
{
    *(volatile uint32_t *)(gMap + off) = v;
}

bool dsi_init(void)
{
    if (gAttempted) {
        return gReady;
    }
    gAttempted = true;
    gLastDbv = 0xffffffffu;
    if (!gMap) {
        gDesc = IOMemoryDescriptor::withPhysicalAddress(DsiPa, DsiLen, kIODirectionInOut);
        if (gDesc) {
            gMapObj = gDesc->map();
        }
        if (gMapObj) {
            gMap = (vm_offset_t)gMapObj->getVirtualAddress();
        }
    }
    if (!gMap) {
        printf("K60-DSI: no mapping of DSI0 at %#x\n", DsiPa);
        return false;
    }
    const uint32_t ver = dsi_rd(DsiHwVersion);
    const uint32_t ctl = dsi_rd(DsiCtrl);
    printf("K60-DSI: DSI0 version=0x%08x ctrl=0x%08x status=0x%08x dma_ctrl=0x%08x tpg=0x%08x\n",
        ver, ctl, dsi_rd(DsiStatus), dsi_rd(DsiCmdDmaCtrl), dsi_rd(DsiTpgCtrl));
    if ((ver >> 28) != 2 || (ctl & 5u) != 5u) {
        printf("K60-DSI: DSI0 is not a running command-mode DSI 2.x controller; no DCS\n");
        return false;
    }
    gReady = true;
    return true;
}

/* One DCS write: short 0x05/0x15 or long 0x39, virtual channel 0.  Same FIFO
 * flow as the validated PongDsiPanel.cpp bring-up path. */
int dsi_dcs(const uint8_t *buf, uint32_t len, bool lp)
{
    uint32_t words[2 + (DsiMaxPayload + 3) / 4];
    uint32_t n = 0, i;

    if (!gMap || !len || len > DsiMaxPayload) {
        return -1;
    }
    if (len <= 2) {
        words[n++] = 1u << 31 | (len == 1 ? 0x05u : 0x15u) << 16 |
            (len == 2 ? uint32_t(buf[1]) << 8 : 0u) | buf[0];
    } else {
        words[n++] = 1u << 31 | 1u << 30 | 0x39u << 16 | len;
        for (i = 0; i < len; i += 4) {
            uint32_t w = 0;
            for (uint32_t b = 0; b < 4 && i + b < len; ++b) {
                w |= uint32_t(buf[i + b]) << (8 * b);
            }
            words[n++] = w;
        }
    }
    const uint32_t bytes = n * 4;
    if (n & 1u) {
        words[n++] = 0; /* the FIFO takes an even number of words */
    }

    int rc = 0;
    for (i = 0; i < 250 && (dsi_rd(DsiStatus) & DsiDmaBusy); ++i) {
        IODelay(20);
    }
    if (dsi_rd(DsiStatus) & DsiDmaBusy) {
        rc = -2;
    } else {
        for (i = 0; i < 1000 && (dsi_rd(DsiStatus) & DsiMdpBusy); ++i) {
            IODelay(20);
        }
        const uint32_t tpg = dsi_rd(DsiTpgCtrl);
        const uint32_t dma = dsi_rd(DsiCmdDmaCtrl);
        const uint32_t trig = dsi_rd(DsiTrigCtrl);
        if ((trig & 0xfu) != DsiTrigSw) {
            dsi_wr(DsiTrigCtrl, (trig & ~0xfu) | DsiTrigSw);
        }
        dsi_wr(DsiIntCtrl, (dsi_rd(DsiIntCtrl) & DsiIntEnableBits) | DsiIntDmaDone);
        dsi_wr(DsiTpgCtrl, DsiTpgFifoOn);
        for (uint32_t w = 0; w < n; ++w) {
            dsi_wr(DsiTpgCmdDmaInitVal, words[w]);
        }
        dsi_wr(DsiCmdDmaCtrl, (dma & ~(1u << 31 | 1u << 30 | 1u << 26)) | 1u << 28 |
            (lp ? 1u << 26 : 0u));
        dsi_wr(DsiDmaCmdLength, bytes);
        dsi_wr(DsiCmdDmaSwTrigger, 1);
        bool done = false;
        for (i = 0; i < 1250 && !done; ++i) { /* 25 ms */
            done = (dsi_rd(DsiIntCtrl) & DsiIntDmaDone) != 0;
            if (!done) {
                IODelay(20);
            }
        }
        if (!(dsi_rd(DsiStatus) & DsiDmaBusy)) {
            dsi_wr(DsiIntCtrl, (dsi_rd(DsiIntCtrl) & DsiIntEnableBits) | DsiIntDmaDone);
            dsi_wr(DsiTpgCtrl, 0);
            dsi_wr(DsiTpgDmaFifoReset, 1);
            IODelay(1);
            dsi_wr(DsiTpgDmaFifoReset, 0);
            dsi_wr(DsiTpgCtrl, tpg);
            dsi_wr(DsiCmdDmaCtrl, dma);
            if ((trig & 0xfu) != DsiTrigSw) {
                dsi_wr(DsiTrigCtrl, trig);
            }
        }
        if (!done) {
            rc = -3;
        }
    }
    if (rc) {
        ++gFailures;
        if (gFailures <= 8) {
            printf("K60-DSI: DCS 0x%02x (%u bytes) failed %d status=0x%x int=0x%x\n",
                buf[0], len, rc, dsi_rd(DsiStatus), dsi_rd(DsiIntCtrl));
        }
    }
    return rc;
}

} // namespace

extern "C" bool k60_dsi_init(void);
extern "C" int k60_dsi_set_dbv(uint32_t dbv);
extern "C" int k60_dsi_panel_on(void);
extern "C" int k60_dsi_panel_off(void);
extern "C" uint32_t k60_dsi_last_dbv(void);

extern "C" bool
k60_dsi_init(void)
{
    return dsi_init();
}

/* 0..0xfff; 12-bit DBV, most significant byte first (bl-inverted-dbv wire
 * order on this panel, as validated by brightness-19). */
extern "C" int
k60_dsi_set_dbv(uint32_t dbv)
{
    if (!dsi_init()) {
        return -1;
    }
    if (dbv > 0xfff) {
        dbv = 0xfff;
    }
    uint8_t payload[3] = { 0x51, (uint8_t)(dbv >> 8), (uint8_t)dbv };
    const int rc = dsi_dcs(payload, sizeof(payload), false);
    if (rc == 0) {
        gLastDbv = dbv;
    }
    return rc;
}

extern "C" uint32_t
k60_dsi_last_dbv(void)
{
    return gLastDbv;
}

/* True panel wake: DCS 0x11 Sleep Out, 120 ms, DCS 0x29 Display On, 20 ms.
 * The caller sends the brightness after this returns. */
extern "C" int
k60_dsi_panel_on(void)
{
    uint8_t sleep_out = 0x11;
    uint8_t display_on = 0x29;
    int rc;

    if (!dsi_init()) {
        return -1;
    }
    rc = dsi_dcs(&sleep_out, 1, false);
    if (rc != 0) {
        return rc;
    }
    IODelay(120 * 1000);
    rc = dsi_dcs(&display_on, 1, false);
    if (rc != 0) {
        return rc;
    }
    IODelay(20 * 1000);
    return 0;
}

/* True panel sleep: DCS 0x28 Display Off, 20 ms, DCS 0x10 Enter Sleep, 100 ms
 * (the live m11a term sequence).  DBV 0 alone is not a panel sleep. */
extern "C" int
k60_dsi_panel_off(void)
{
    uint8_t display_off = 0x28;
    uint8_t sleep_in = 0x10;
    int rc;

    if (!dsi_init()) {
        return -1;
    }
    rc = dsi_dcs(&display_off, 1, false);
    if (rc != 0) {
        return rc;
    }
    IODelay(20 * 1000);
    rc = dsi_dcs(&sleep_in, 1, false);
    if (rc != 0) {
        return rc;
    }
    IODelay(100 * 1000);
    return 0;
}

/* Remove the inherited 60-frame DPU autorefresh divider (0x8000003c -> 0x80000001)
 * on the active command-mode INTF. Without this, the panel only pulls from GOP
 * memory once every 60 TE frames (~1-2 FPS) even when the GPU & app run at 60 FPS. */
static vm_offset_t
dpu_map_page(uint32_t pa, IOMemoryDescriptor **desc_out, IOMemoryMap **map_out)
{
    *desc_out = IOMemoryDescriptor::withPhysicalAddress(pa, 0x1000, kIODirectionInOut);
    if (!*desc_out) {
        return 0;
    }
    *map_out = (*desc_out)->map();
    if (!*map_out) {
        (*desc_out)->release();
        *desc_out = nullptr;
        return 0;
    }
    return (vm_offset_t)(*map_out)->getVirtualAddress();
}

static void
dpu_unmap_page(IOMemoryDescriptor *desc, IOMemoryMap *map)
{
    if (map) {
        map->release();
    }
    if (desc) {
        desc->release();
    }
}

extern "C" void
k60_dsi_autorefresh_one(void)
{
    IOMemoryDescriptor *gcc_d = nullptr, *dc_d = nullptr, *pw_d = nullptr;
    IOMemoryMap *gcc_m = nullptr, *dc_m = nullptr, *pw_m = nullptr;
    vm_offset_t gcc = dpu_map_page(0x00137000u, &gcc_d, &gcc_m);
    vm_offset_t dc  = dpu_map_page(0x0af08000u, &dc_d, &dc_m);
    vm_offset_t pw  = dpu_map_page(0x0af09000u, &pw_d, &pw_m);
    if (!gcc || !dc || !pw) {
        printf("K60-DISP: autorefresh skipped (clock map failed)\n");
        dpu_unmap_page(gcc_d, gcc_m);
        dpu_unmap_page(dc_d, dc_m);
        dpu_unmap_page(pw_d, pw_m);
        return;
    }
    const uint32_t gate = *(volatile uint32_t *)(gcc + 0x04);
    const uint32_t ahb  = *(volatile uint32_t *)(dc + 0xa4);
    const uint32_t gdsc = *(volatile uint32_t *)(pw + 0x00);
    dpu_unmap_page(gcc_d, gcc_m);
    dpu_unmap_page(dc_d, dc_m);
    dpu_unmap_page(pw_d, pw_m);
    if ((gate & 0x80000000u) || (ahb & 0x80000000u) || !(gdsc & 0x80000000u)) {
        printf("K60-DISP: autorefresh skipped (gate=0x%x ahb=0x%x gdsc=0x%x)\n", gate, ahb, gdsc);
        return;
    }
    uint32_t mask = 0;
    for (unsigned i = 0; i < 6; ++i) {
        IOMemoryDescriptor *d = nullptr;
        IOMemoryMap *m = nullptr;
        vm_offset_t ctl = dpu_map_page(0x0ae16000u + i * 0x1000u, &d, &m);
        if (ctl) {
            mask |= *(volatile uint32_t *)(ctl + 0xf4);
        }
        dpu_unmap_page(d, m);
    }
    int active = 1;
    for (unsigned i = 0; i < 4; ++i) {
        if (mask & (1u << i)) {
            active = (int)i;
            break;
        }
    }
    IOMemoryDescriptor *id = nullptr;
    IOMemoryMap *im = nullptr;
    vm_offset_t intf = dpu_map_page(0x0ae35000u + (uint32_t)active * 0x1000u, &id, &im);
    if (!intf) {
        printf("K60-DISP: autorefresh skipped (INTF%d map failed)\n", active);
        return;
    }
    const uint32_t before = *(volatile uint32_t *)(intf + 0x2b4);
    const uint32_t te_en  = *(volatile uint32_t *)(intf + 0x284);
    const uint32_t vsync  = *(volatile uint32_t *)(intf + 0x00c);
    const uint32_t cfg    = *(volatile uint32_t *)(intf + 0x004);
    uint32_t after = before;
    if ((before & 0x80000000u) && (before & 0xffffu) != 1u) {
        *(volatile uint32_t *)(intf + 0x2b4) = (before & ~0xffffu) | 1u;
        __asm__ volatile("dsb sy" ::: "memory");
        after = *(volatile uint32_t *)(intf + 0x2b4);
    }
    printf("K60-DISP: INTF%d mask=0x%x cfg=0x%x te=0x%x vsync=0x%x autorefresh 0x%x -> 0x%x\n",
        active, mask, cfg, te_en, vsync, before, after);
    dpu_unmap_page(id, im);
}

/* SM8475 EPSS CPU/L3 frequency probe & non-turbo top vote.
 * Verified K60 DT layout (drivers/PongPower/K60CpuFreqPlan.h):
 *   d0=0x17d91000 (4x A510), d1=0x17d92000 (3x A710), d2=0x17d93000 (1x X2),
 *   L3=0x17d90000, PDMEM=0x17d09000 (perf-lock vote at 0x804 + 4*domain).
 * Never writes DCVS_CTRL (0xb0) or LMh IRQ regs (0x304/0x308). */
namespace {
constexpr uint32_t kEpssDomPa[3] = {0x17d91000u, 0x17d92000u, 0x17d93000u};
constexpr unsigned kEpssDomCores[3] = {4u, 3u, 1u};
constexpr uint32_t kEpssL3Pa = 0x17d90000u;
constexpr uint32_t kEpssPdmemPa = 0x17d09000u;
constexpr uint32_t kEpssRegEn = 0x00u;
constexpr uint32_t kEpssRegState = 0x20u;
constexpr uint32_t kEpssRegL3Vote = 0x90u;
constexpr uint32_t kEpssRegDcvs = 0xb0u;
constexpr uint32_t kEpssRegLut = 0x100u;
constexpr uint32_t kEpssRegLim = 0x30cu;
constexpr uint32_t kEpssRegPerf = 0x320u;
constexpr uint32_t kEpssPdmemOff = 0x804u;
constexpr uint32_t kEpssXoKHz = 19200u;
constexpr uint32_t kEpssGpllHalfKHz = 300000u;

struct EpssDomState {
    bool voted;
    uint32_t topLv;
    uint32_t topMHz;
    uint32_t preMHz;
};
static EpssDomState g_epss_dom[3] = {};
static bool g_epss_l3_voted = false;
static uint32_t g_epss_l3_lv = 0;
static uint32_t g_epss_l3_mhz = 0;

static inline uint32_t epss_rd32(vm_offset_t base, uint32_t reg) {
    return *(volatile uint32_t *)(base + reg);
}

static inline void epss_wr32(vm_offset_t base, uint32_t reg, uint32_t val) {
    *(volatile uint32_t *)(base + reg) = val;
    __asm__ volatile("dsb oshst" ::: "memory");
}

static int epss_pick_top(vm_offset_t va, bool skip_turbo, uint32_t *mhz_out) {
    int best = -1;
    uint32_t best_khz = 0, prev_khz = 0;
    for (unsigned i = 0; i < 40; ++i) {
        uint32_t row = epss_rd32(va, kEpssRegLut + i * 4);
        uint32_t khz = (row >> 30) ? (kEpssXoKHz * (row & 0xffu)) : kEpssGpllHalfKHz;
        if (i > 0 && khz == prev_khz) {
            break;
        }
        prev_khz = khz;
        if (skip_turbo && ((row >> 16) & 7u) == 1u) {
            continue;
        }
        if (khz >= best_khz) {
            best = (int)i;
            best_khz = khz;
        }
    }
    if (mhz_out) {
        *mhz_out = best_khz / 1000u;
    }
    return best;
}
} // namespace

extern "C" void
k60_epss_poll(int initial)
{
    IOMemoryDescriptor *pd_d = nullptr;
    IOMemoryMap *pd_m = nullptr;
    vm_offset_t pd_va = dpu_map_page(kEpssPdmemPa, &pd_d, &pd_m);

    uint32_t cur_mhz[3] = {}, vote_reg[3] = {};
    unsigned en_bits[3] = {};
    for (unsigned d = 0; d < 3; ++d) {
        IOMemoryDescriptor *dd = nullptr;
        IOMemoryMap *dm = nullptr;
        vm_offset_t va = dpu_map_page(kEpssDomPa[d], &dd, &dm);
        if (!va) {
            continue;
        }
        uint32_t en = epss_rd32(va, kEpssRegEn) & 1u;
        uint32_t dcvs = epss_rd32(va, kEpssRegDcvs) & 1u;
        uint32_t lim = epss_rd32(va, kEpssRegLim);
        uint32_t st = epss_rd32(va, kEpssRegState) & 0xffu;
        uint32_t pv = epss_rd32(va, kEpssRegPerf) & 0xffu;
        uint32_t pdv = pd_va ? (epss_rd32(pd_va, kEpssPdmemOff + d * 4u) & 0xffu) : 0u;
        en_bits[d] = en;
        cur_mhz[d] = (st * kEpssXoKHz) / 1000u;
        vote_reg[d] = pv;

        if (!g_epss_dom[d].voted && en) {
            uint32_t top_mhz = 0;
            int top_lv = epss_pick_top(va, true, &top_mhz);
            if (top_lv >= 0) {
                uint32_t pre_mhz = cur_mhz[d];
                if (pd_va) {
                    epss_wr32(pd_va, kEpssPdmemOff + d * 4u, (uint32_t)top_lv);
                }
                epss_wr32(va, kEpssRegPerf, (uint32_t)top_lv);
                if (dcvs) {
                    for (unsigned c = 1; c < kEpssDomCores[d]; ++c) {
                        epss_wr32(va, kEpssRegPerf + c * 4u, (uint32_t)top_lv);
                    }
                }
                IOSleep(10);
                uint32_t post_st = epss_rd32(va, kEpssRegState) & 0xffu;
                uint32_t post_pv = epss_rd32(va, kEpssRegPerf) & 0xffu;
                uint32_t post_pd = pd_va ? (epss_rd32(pd_va, kEpssPdmemOff + d * 4u) & 0xffu) : 0u;
                uint32_t post_mhz = (post_st * kEpssXoKHz) / 1000u;
                g_epss_dom[d].voted = true;
                g_epss_dom[d].topLv = (uint32_t)top_lv;
                g_epss_dom[d].topMHz = top_mhz;
                g_epss_dom[d].preMHz = pre_mhz;
                cur_mhz[d] = post_mhz;
                vote_reg[d] = post_pv;
                printf("K60-EPSS: d%u en=%u dcvs=%u lim=0x%x pre=%uMHz pv=%u->%u pd=%u->%u top=lv%d@%uMHz post=%uMHz\n",
                       d, en, dcvs, lim, pre_mhz, pv, post_pv, pdv, post_pd, top_lv, top_mhz, post_mhz);
            }
        } else if (initial) {
            printf("K60-EPSS: d%u en=%u dcvs=%u lim=0x%x cur=%uMHz pv=%u pd=%u (deferred)\n",
                   d, en, dcvs, lim, cur_mhz[d], pv, pdv);
        }
        dpu_unmap_page(dd, dm);
    }
    dpu_unmap_page(pd_d, pd_m);

    uint32_t l3_vote = 0, l3_en = 0;
    IOMemoryDescriptor *l3d = nullptr;
    IOMemoryMap *l3m = nullptr;
    vm_offset_t l3_va = dpu_map_page(kEpssL3Pa, &l3d, &l3m);
    if (l3_va) {
        l3_en = epss_rd32(l3_va, kEpssRegEn) & 1u;
        l3_vote = epss_rd32(l3_va, kEpssRegL3Vote) & 0xffu;
        if (!g_epss_l3_voted && l3_en) {
            uint32_t top_mhz = 0;
            int top_lv = epss_pick_top(l3_va, false, &top_mhz);
            if (top_lv >= 0) {
                uint32_t pre_v = l3_vote;
                epss_wr32(l3_va, kEpssRegL3Vote, (uint32_t)top_lv);
                l3_vote = epss_rd32(l3_va, kEpssRegL3Vote) & 0xffu;
                g_epss_l3_voted = true;
                g_epss_l3_lv = (uint32_t)top_lv;
                g_epss_l3_mhz = top_mhz;
                printf("K60-EPSS: L3 en=%u vote=%u->%u top=lv%d@%uMHz\n",
                       l3_en, pre_v, l3_vote, top_lv, top_mhz);
            }
        } else if (initial) {
            printf("K60-EPSS: L3 en=%u vote=%u (deferred)\n", l3_en, l3_vote);
        }
        dpu_unmap_page(l3d, l3m);
    }

    if (!initial) {
        printf("K60-EPSS: d0=%u/%u(lv%u) d1=%u/%u(lv%u) d2=%u/%u(lv%u) L3=lv%u@%u\n",
               cur_mhz[0], g_epss_dom[0].topMHz, vote_reg[0],
               cur_mhz[1], g_epss_dom[1].topMHz, vote_reg[1],
               cur_mhz[2], g_epss_dom[2].topMHz, vote_reg[2],
               l3_vote, g_epss_l3_mhz);
    }
}

/* SM8475 DPU 8.1 Apps-SMMU Stage-1 Zero-Copy Direct Scanout Mapper.
 * Modeled directly on menglilongxia/UniXNU-liuqin-ipados27 (exact same SoC + iOS 27 24A446).
 * Maps 0x15000000 (Apps SMMU) to locate stream 0x2800 (SM8475) or 0x1c00 (SM8550).
 * Keeps 0x80000000..0xffffffff as two 1 GiB identity blocks so GOP (0xb8000000) never faults,
 * adds 4x32 MiB L3 windows at 0x10000000..0x17ffffff, watches FSR for 50 ms, and auto-reverts
 * to CPU copy on any mismatch or fault. */
extern "C" volatile uint32_t native_ufs_dpu_state = 0;

namespace {
constexpr uint32_t kDpuSmmuPa = 0x15000000u;
constexpr uint32_t kDpuSmmuLen = 0xd0000u;
constexpr uint32_t kDpuWindow = 0x10000000u;
constexpr uint32_t kDpuSlots = 4u;
constexpr uint32_t kDpuSlotBytes = 32u << 20;
constexpr uint32_t kDpuSlotTables = kDpuSlotBytes >> 21; // 16 L3 tables per slot
constexpr uint32_t kDpuFaults = 0xc00001feu;

static IOMemoryMap *g_dpu_smmu_map = nullptr;
static IOBufferMemoryDescriptor *g_dpu_tables_desc = nullptr;
static uint64_t *g_dpu_tables = nullptr;
static uintptr_t g_dpu_cb = 0;
static IOLock *g_dpu_lock = nullptr;

static inline uint32_t smmu_rd32(uintptr_t base, uint32_t reg) {
    return *(volatile uint32_t *)(base + reg);
}

static inline void smmu_wr32(uintptr_t base, uint32_t reg, uint32_t val) {
    *(volatile uint32_t *)(base + reg) = val;
    __asm__ volatile("dsb sy" ::: "memory");
}

static void dpu_clean(const void *start, size_t length) {
    const uint8_t *p = (const uint8_t *)start;
    for (size_t off = 0; off < length; off += 64) {
        __asm__ volatile("dc civac, %0" :: "r"(p + off) : "memory");
    }
    __asm__ volatile("dsb sy" ::: "memory");
}

static bool dpu_tlb_flush(uintptr_t cb) {
    smmu_wr32(cb, 0x618, 0); // TLBIALL
    smmu_wr32(cb, 0x7f0, 0); // TLBSYNC
    for (unsigned spin = 0; spin < 100000; ++spin) {
        if (!(smmu_rd32(cb, 0x7f4) & 1u)) {
            return true;
        }
    }
    return false;
}
} // namespace

extern "C" uint32_t
k60_dpu_smmu_fsr(void)
{
    return g_dpu_cb ? smmu_rd32(g_dpu_cb, 0x58) : 0xffffffffu;
}

extern "C" uint32_t
native_ufs_dpu_map(unsigned slot, const uint64_t *pages, unsigned count)
{
    if (!g_dpu_tables || !g_dpu_cb || !g_dpu_lock || slot >= kDpuSlots || count > kDpuSlotBytes / 4096u) {
        return 0;
    }
    uint64_t *l3 = g_dpu_tables + 1024 + (size_t)slot * kDpuSlotTables * 512;
    const uint64_t attrs = (1ULL << 10) | (1ULL << 6); // AF=1, AP=RW EL1/EL0, Normal-NC idx 0
    for (unsigned i = 0; i < kDpuSlotTables * 512; ++i) {
        if (i < count && (pages[i] & 0xfffu)) {
            return 0;
        }
        l3[i] = i < count ? (pages[i] | attrs | 3ULL) : 0ULL;
    }
    dpu_clean(l3, kDpuSlotTables * 4096u);
    IOLockLock(g_dpu_lock);
    const bool synced = dpu_tlb_flush(g_dpu_cb);
    IOLockUnlock(g_dpu_lock);
    return synced ? (kDpuWindow + slot * kDpuSlotBytes) : 0;
}

extern "C" void
k60_dpu_direct_init(void)
{
    if (native_ufs_dpu_state) {
        return;
    }
    IOMemoryDescriptor *desc = IOMemoryDescriptor::withPhysicalAddress(kDpuSmmuPa, kDpuSmmuLen, kIODirectionInOut);
    IOMemoryMap *map = desc ? desc->map(kIOMapAnywhere | kIOMapInhibitCache) : nullptr;
    if (desc) {
        desc->release();
    }
    if (!map || !map->getVirtualAddress()) {
        if (map) map->release();
        native_ufs_dpu_state = 0xdead0001u;
        printf("K60-DPU-SMMU: map failed\n");
        return;
    }
    g_dpu_smmu_map = map;
    const uintptr_t s = (uintptr_t)map->getVirtualAddress();
    const uint32_t idr0 = smmu_rd32(s, 0x20);
    const uint32_t idr1 = smmu_rd32(s, 0x24);
    const unsigned groups = (idr0 & 0xffu) > 128u ? 128u : (idr0 & 0xffu);
    const unsigned banks = idr1 & 0xffu;
    const unsigned pages = 1u << (((idr1 >> 28) & 7u) + 1u);

    const uint32_t cand_sids[2] = {0x2800u, 0x1c00u};
    unsigned matched_grp = 0xffffffffu, matched_bank = 0xffffffffu;
    uint32_t matched_sid = 0, matched_smr = 0, matched_s2cr = 0, matched_cbar = 0, matched_cba2r = 0, matched_sctlr = 0;
    for (unsigned sidx = 0; sidx < 2 && matched_grp == 0xffffffffu; ++sidx) {
        const uint32_t target = cand_sids[sidx];
        for (unsigned i = 0; i < groups; ++i) {
            const uint32_t smr = smmu_rd32(s, 0x800u + 4u * i);
            if (!(smr & 0x80000000u)) continue;
            const uint32_t mask = (smr >> 16) & 0x7fffu;
            if ((smr ^ target) & 0x7fffu & ~mask) continue;
            const uint32_t s2cr = smmu_rd32(s, 0xc00u + 4u * i);
            const unsigned bank = s2cr & 0xffu;
            matched_sid = target;
            matched_grp = i;
            matched_bank = bank;
            matched_smr = smr;
            matched_s2cr = s2cr;
            if (((s2cr >> 16) & 3u) == 0u && bank < banks && (pages + banks) * 4096u <= kDpuSmmuLen) {
                const uintptr_t cb = s + (uintptr_t)(pages + bank) * 4096u;
                matched_cbar = smmu_rd32(s, 0x1000u + 4u * bank);
                matched_cba2r = smmu_rd32(s, 0x1800u + 4u * bank);
                matched_sctlr = smmu_rd32(cb, 0x0);
            }
            break;
        }
    }
    printf("K60-DPU-SMMU: grp=%u banks=%u pages=%u match sid=0x%x g=%u b=%u smr=0x%x s2cr=0x%x cbar=0x%x cba2r=0x%x sctlr=0x%x\n",
           groups, banks, pages, matched_sid, matched_grp, matched_bank,
           matched_smr, matched_s2cr, matched_cbar, matched_cba2r, matched_sctlr);

    if (matched_grp == 0xffffffffu || matched_bank >= banks ||
        ((matched_s2cr >> 16) & 3u) != 0u || (matched_sctlr & 1u) != 0u ||
        ((matched_cbar >> 16) & 3u) != 1u) {
        native_ufs_dpu_state = 0xdead0001u;
        printf("K60-DPU-SMMU: skipped (state=0x%x)\n", (unsigned)native_ufs_dpu_state);
        return;
    }

    const uintptr_t cb = s + (uintptr_t)(pages + matched_bank) * 4096u;
    const size_t bytes = (2u + kDpuSlots * kDpuSlotTables) * 4096u;
    IOBufferMemoryDescriptor *tables = IOBufferMemoryDescriptor::inTaskWithOptions(
        kernel_task,
        (IOOptionBits)kIODirectionInOut | (IOOptionBits)kIOMemoryPhysicallyContiguous | (IOOptionBits)kIOMemoryMapperNone,
        bytes, 4096);
    g_dpu_lock = IOLockAlloc();
    if (!tables || !g_dpu_lock) {
        if (tables) tables->release();
        native_ufs_dpu_state = 0xdead0002u;
        printf("K60-DPU-SMMU: alloc failed\n");
        return;
    }
    g_dpu_tables_desc = tables;
    uint64_t *l1 = (uint64_t *)tables->getBytesNoCopy();
    const uint64_t pa = tables->getPhysicalSegment(0, nullptr, kIOMemoryMapperNone);
    bzero(l1, bytes);
    const uint64_t attrs = (1ULL << 10) | (1ULL << 6);
    l1[0] = pa | 3ULL;
    l1[2] = 0x80000000ULL | attrs | 1ULL;
    l1[3] = 0xc0000000ULL | attrs | 1ULL;
    for (uint32_t t = 0; t < kDpuSlots * kDpuSlotTables; ++t) {
        l1[(kDpuWindow >> 21) + t] = (pa + (uint64_t)(2u + t) * 4096ULL) | 3ULL;
    }
    dpu_clean(l1, bytes);

    const uint32_t old[5] = {
        smmu_rd32(cb, 0x20), smmu_rd32(cb, 0x24), smmu_rd32(cb, 0x10),
        smmu_rd32(cb, 0x30), smmu_rd32(cb, 0x38)
    };
    auto undo = [&](uint32_t why) {
        smmu_wr32(cb, 0x0, matched_sctlr);
        __asm__ volatile("isb" ::: "memory");
        smmu_wr32(cb, 0x20, old[0]);
        smmu_wr32(cb, 0x24, old[1]);
        smmu_wr32(cb, 0x10, old[2]);
        smmu_wr32(cb, 0x30, old[3]);
        smmu_wr32(cb, 0x38, old[4]);
        const uint32_t fsr = smmu_rd32(cb, 0x58);
        if (fsr & (1u << 30)) smmu_wr32(cb, 0x8, 1u);
        if (fsr & kDpuFaults) smmu_wr32(cb, 0x58, fsr);
        (void)dpu_tlb_flush(cb);
        native_ufs_dpu_state = why;
    };

    smmu_wr32(cb, 0x20, (uint32_t)pa);
    smmu_wr32(cb, 0x24, (uint32_t)(pa >> 32));
    smmu_wr32(cb, 0x10, 5u | (7u << 15));    // TCR2: PASIZE=48b, SEP=7
    smmu_wr32(cb, 0x30, 32u | (1u << 23));   // TCR: T0SZ=32, non-cacheable walks
    smmu_wr32(cb, 0x38, 0x44u);              // MAIR0: Normal-NC
    if (smmu_rd32(cb, 0x20) != (uint32_t)pa || smmu_rd32(cb, 0x30) != (32u | (1u << 23))) {
        undo(0xdead0003u);
        printf("K60-DPU-SMMU: bank ignored writes (state=0x%x)\n", (unsigned)native_ufs_dpu_state);
        return;
    }
    if (!dpu_tlb_flush(cb)) {
        undo(0xdead0004u);
        printf("K60-DPU-SMMU: TLB flush timeout (state=0x%x)\n", (unsigned)native_ufs_dpu_state);
        return;
    }
    smmu_wr32(cb, 0x0, 1u | (1u << 5) | (1u << 6)); // SCTLR: M | CFRE | CFIE
    __asm__ volatile("isb" ::: "memory");

    uint32_t fsr = 0, us = 0;
    for (; us < 50000; us += 500) {
        fsr = smmu_rd32(cb, 0x58);
        if (fsr & kDpuFaults) break;
        IODelay(500);
    }
    if (fsr & kDpuFaults) {
        const uint32_t far_l = smmu_rd32(cb, 0x60), far_h = smmu_rd32(cb, 0x64), fsynr0 = smmu_rd32(cb, 0x68);
        undo(0xdead0005u);
        printf("K60-DPU-SMMU: FAULT fsr=0x%x far=0x%x%08x fsynr0=0x%x at %uus (reverted)\n",
               fsr, far_h, far_l, fsynr0, us);
        return;
    }
    g_dpu_tables = l1;
    g_dpu_cb = cb;
    native_ufs_dpu_state = 0x80000000u | matched_bank;
    printf("K60-DPU-SMMU: ACTIVE bank=%u state=0x%x window=0x%x..0x%x (50ms watch clean)\n",
           matched_bank, (unsigned)native_ufs_dpu_state, kDpuWindow, kDpuWindow + kDpuSlots * kDpuSlotBytes);
}
