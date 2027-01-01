#!/usr/bin/env python3
"""Produce build/native-legacy-display/libNativeLegacyDisplay.late.a for the tree.

Called by board.toml [kernel].archives as `build-k60-legacy-display-archive.py --tree .`:

  1. stage the GopFramebuffer component under drivers/ if it is missing;
  2. generate OriginalLegacyFramebufferABI.h with the native 24A446 iPhone17,2 fixture;
  3. compile NativeLegacyDisplay.cpp with scripts/build-k60-driver.sh;
  4. strip __mod_init_func from NativeLegacyDisplay.o and globalize its static ctor
     so LegacyDisplayProbe invokes it AFTER IOMobileGraphicsFamily loads;
  5. compile LegacyDisplayProbe.cpp, original-bindings.S, original-addresses.S, and
     minimal GPU-trace/Adreno-fence stubs;
  6. pack libNativeLegacyDisplay.late.a and write build-report.json.
"""
import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

STAGE0_TRACE_STUBS = """/* Stage-0 links the display component without the GPU addon / SM8550 DPU. */
typedef unsigned int u32;
typedef unsigned long long u64;
int native_gpu_trace_enabled(void) { return 0; }
void native_gpu_trace_record(u32 e, u32 p, const u64 *v, u32 c)
{ (void)e; (void)p; (void)v; (void)c; }
u32 native_gpu_trace_snapshot(void *o, u32 b)
{ (void)o; (void)b; return 0; }
int native_adreno_fences(u32 *s, u32 *r)
{
    extern int pong_adreno_cp_pending(void) __attribute__((weak));
    static u32 g_done = 0;
    if (!pong_adreno_cp_pending) { *s = 0; *r = 0; return 1; }
    int p = pong_adreno_cp_pending();
    if (p > 0) {
        if (s) *s = g_done + 1u;
        if (r) *r = g_done;
    } else {
        g_done += 1u;
        if (s) *s = g_done;
        if (r) *r = g_done;
    }
    return 1;
}
int native_adreno_fences_detail(u32 *a, u32 *b, u32 *c)
{
    if (c) { c[0] = 0; c[1] = 0; c[2] = 0; }
    return native_adreno_fences(a, b);
}
"""

REFERENCE = Path("/opt/k60/project/repos/UniXNU/drivers/GopFramebuffer")


def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd))
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def compile_kernel_cpp(tree: Path, src: Path, obj: Path, env: dict):
    """Compile a C++ kernel driver file using the exact XNU IOKit compile record."""
    rec_path = tree / os.environ.get(
        "UNIXNU_DRIVER_RECORD",
        "build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/iokit/DEVELOPMENT/IOCommandGate.cpo.json",
    )
    rec = json.loads(rec_path.read_text().strip().rstrip(","))
    cmd = list(rec.get("arguments") or shlex.split(rec["command"]))
    out_cmd = []
    skip_next = False
    for idx, tok in enumerate(cmd):
        if skip_next:
            skip_next = False
            continue
        if idx == 0:
            out_cmd.append("clang++")
            out_cmd.extend(["-target", "arm64e-apple-ios27.0"])
            continue
        if tok in ("-o", "-MF", "-MT", "-MQ", "-c"):
            if tok != "-c":
                skip_next = True
            continue
        if tok.endswith((".cpp", ".c", ".m", ".mm", ".s", ".S")):
            continue
        if tok in ("-MD", "-MMD", "-MP", "-Werror"):
            continue
        out_cmd.append(tok)
    out_cmd.extend(["-Wno-unused-parameter", "-Wno-missing-designated-field-initializers",
                    "-c", str(src), "-o", str(obj)])
    run(out_cmd, cwd=rec["directory"], env=env)


def defer_mod_init(obj_path: Path) -> None:
    """Move __mod_init_func into __DATA,__k60_disp_init so the probe can call
    the constructors inside OSMetaClass::preModLoad/postModLoad."""
    import struct

    raw_obj = bytearray(obj_path.read_bytes())
    magic, _, _, _, ncmds, _ = struct.unpack_from("<6I", raw_obj, 0)
    if magic != 0xfeedfacf:
        raise SystemExit(f"Unexpected Mach-O magic {hex(magic)} in {obj_path}")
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
                    raw_obj[soff:soff + 16] = b"__k60_disp_init\x00"
                    raw_obj[soff + 16:soff + 32] = b"__DATA\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
                    struct.pack_into("<I", raw_obj, soff + 64, 0)  # S_REGULAR
                    renamed += 1
                soff += 80
        off += cmdsz
    if renamed != 1:
        raise SystemExit(f"Expected 1 __mod_init_func section in {obj_path.name}, found {renamed}")
    obj_path.write_bytes(raw_obj)
    print(f"+ deferred __mod_init_func -> __DATA,__k60_disp_init in {obj_path.name}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", default=".")
    ap.add_argument("--gpu-probe", action="store_true")
    ap.add_argument("--gpu-probe-stage", choices=("gmu", "cp", "client"), default="gmu")
    args = ap.parse_args()
    tree = Path(args.tree).resolve()
    scripts = tree / "scripts"
    out = tree / "build/native-legacy-display"
    out.mkdir(parents=True, exist_ok=True)

    # Clean stale objects so old stubs cannot linger
    for stale in out.glob("*.o"):
        stale.unlink()

    component = tree / "drivers/GopFramebuffer"
    if not component.is_dir():
        if not REFERENCE.is_dir():
            raise SystemExit(f"GopFramebuffer component missing and no reference at {REFERENCE}")
        shutil.copytree(REFERENCE, component)

    # 24A446 IOMobileFramebufferLegacy::swap_submit gates enqueueing on [this+7180] (requested != 0);
    # with {1,0,0,1,1,{}} (skipRequested=1), requested stays 0 and every swap returns success without
    # calling validateSwap()/kickSwapQueue(). Patch announcePoweredByFirmware() to {0,1,0,1,1,{}}.
    nld_src = component / "NativeLegacyDisplay.cpp"
    nld_txt = nld_src.read_text(encoding="utf-8")
    old_req = "OriginalLegacyStateRequest request={1,0,0,1,1,{}};"
    new_req = "OriginalLegacyStateRequest request={0,1,0,1,1,{}};"
    if old_req in nld_txt:
        nld_src.write_text(nld_txt.replace(old_req, new_req, 1), encoding="utf-8")
        print("+ patched announcePoweredByFirmware() request={0,1,0,1,1,{}} in NativeLegacyDisplay.cpp")
    elif new_req not in nld_txt:
        raise SystemExit(f"Unexpected announcePoweredByFirmware() body in {nld_src}")

    # The firmware framebuffer is reserved RAM. K60 chooses its mapping policy
    # in the board probe so the baseline remains selectable by boot argument.
    nld_txt = nld_src.read_text(encoding="utf-8")
    # K60: sheng-vsync=60 must publish fixed 60 Hz IOMFBDisplayRefresh instead of
    # falling back to CoreAnimation's 24..60 Hz default range (which paced UI at ~24 Hz).
    nld_txt = nld_src.read_text(encoding="utf-8")
    for _old, _new in [
        ("if(primary && hz>60 && hz<=240)native_legacy_set_refresh_properties(this);",
         "if(primary && hz>=60 && hz<=240)native_legacy_set_refresh_properties(this);"),
        ("if(hz<=60 || hz>240)return true;", "if(hz<60 || hz>240)return true;"),
        ("if(fixed || locked==1){words[2]=interval;words[3]=machTime;}",
         "if(fixed || locked==1 || hz==60){words[2]=interval;words[3]=machTime;}"),
    ]:
        if _old in nld_txt:
            nld_txt = nld_txt.replace(_old, _new, 1)
    nld_src.write_text(nld_txt, encoding="utf-8")

    old_mapping = "provider->mapDeviceMemoryWithIndex(0,kIOMapInhibitCache)"
    new_mapping = "provider->mapDeviceMemoryWithIndex(0,native_legacy_scanout_cache_mode())"
    declaration = 'extern "C" IOOptionBits native_legacy_scanout_cache_mode(void);\nextern "C" void native_legacy_swap_phase(unsigned phase);\n'
    if old_mapping in nld_txt:
        if nld_txt.count(old_mapping) != 1:
            raise SystemExit("Expected exactly one GOP framebuffer mapping")
        nld_txt = nld_txt.replace(old_mapping, new_mapping)
        hook = 'extern "C" void native_legacy_copy_timing_observed(uint64_t ticks,uint64_t bytes);'
        if nld_txt.count(hook) != 1:
            raise SystemExit("GOP display observation interface changed")
        nld_txt = nld_txt.replace(hook, hook + "\n" + declaration)
        nld_src.write_text(nld_txt, encoding="utf-8")
    elif new_mapping not in nld_txt or 'native_legacy_swap_phase' not in nld_txt:
        if 'native_legacy_scanout_cache_mode' in nld_txt and 'native_legacy_swap_phase' not in nld_txt:
            nld_txt = nld_txt.replace(
                'extern "C" IOOptionBits native_legacy_scanout_cache_mode(void);',
                'extern "C" IOOptionBits native_legacy_scanout_cache_mode(void);\nextern "C" void native_legacy_swap_phase(unsigned phase);',
                1,
            )
            nld_src.write_text(nld_txt, encoding="utf-8")
        else:
            raise SystemExit("Unexpected GOP framebuffer mapping policy")

    # K60 gpu54: gpu53 proved Normal-NC source reads take 185.7 ms (vs 2.87 ms Copyback!).
    # Restore kIOMapCopybackCache (RW so EL1 DC IVAC never traps) and replace the 19.1 ms
    # DC CIVAC (flush_dcache64) over source->getLength() with inline DC IVAC over only the
    # visible height * sourceStride bytes, keeping K60-SPLIT active to measure exact speedup.
    old_src_variants = [
        "IOMemoryMap *source=memory->map(kIOMapAnywhere|kIOMapReadOnly|kIOMapCopybackCache);",
        "IOMemoryMap *source=memory->map(kIOMapAnywhere|kIOMapReadOnly|kIOMapWriteCombineCache);",
    ]
    new_src_map = "IOMemoryMap *source=memory->map(kIOMapAnywhere|kIOMapCopybackCache);"
    old_fls_variants = [
        "flush_dcache64((addr64_t)source->getVirtualAddress(),(unsigned)source->getLength(),false);",
        "/* gpu53: skipped 19.1ms flush_dcache64; source is Normal-NC */",
    ]
    new_src_fls = (
        "{ uint64_t _ctr=0; __asm__ volatile(\"mrs %0, ctr_el0\":\"=r\"(_ctr)); "
        "uint64_t _ln=4ull<<((_ctr>>16)&0xf); "
        "uintptr_t _s=(uintptr_t)source->getVirtualAddress()&~(_ln-1); "
        "uint64_t _len=(uint64_t)height*sourceStride; "
        "if(_len>source->getLength())_len=source->getLength(); "
        "uintptr_t _e=(uintptr_t)source->getVirtualAddress()+_len; "
        "for(;_s<_e;_s+=_ln) __asm__ volatile(\"dc ivac, %0\"::\"r\"(_s):\"memory\"); "
        "__asm__ volatile(\"dsb sy\":::\"memory\"); }"
    )
    matched_map = False
    for _cand in old_src_variants:
        if nld_txt.count(_cand) == 1:
            nld_txt = nld_txt.replace(_cand, new_src_map, 1)
            matched_map = True
            break
    if not matched_map and new_src_map not in nld_txt:
        raise SystemExit("Unexpected source->map() cache mode in NativeLegacyDisplay.cpp")
    matched_fls = False
    for _cand in old_fls_variants:
        if nld_txt.count(_cand) == 1:
            nld_txt = nld_txt.replace(_cand, new_src_fls, 1)
            matched_fls = True
            break
    if not matched_fls and new_src_fls not in nld_txt:
        raise SystemExit("Unexpected flush_dcache64() line in NativeLegacyDisplay.cpp")
    nld_src.write_text(nld_txt, encoding="utf-8")
    print("+ patched source->map() to kIOMapCopybackCache (RW) + visible-region DC IVAC")

    # Instrument the actual tree kickOnce() sub-phases with hard assertions so misses fail fast.
    # Splits v2x into: v2k (validate->kick), map (IOMemoryDescriptor::map),
    # fls (flush_dcache64), copy (copyStart..copyEnd in K60-PERF), unm (OSSafeReleaseNULL).
    nld_txt = nld_src.read_text(encoding="utf-8")
    # Remove any partial gpu51 instrumentation first so re-runs stay idempotent.
    nld_txt = nld_txt.replace("\n        native_legacy_swap_phase(1);", "")
    nld_txt = nld_txt.replace("\n            native_legacy_swap_phase(2);", "")
    nld_txt = nld_txt.replace("\n        native_legacy_swap_phase(2);", "")
    nld_txt = nld_txt.replace("\n        native_legacy_swap_phase(3);", "")
    nld_txt = nld_txt.replace("\n        native_legacy_swap_phase(4);", "")
    nld_txt = nld_txt.replace("\n        native_legacy_swap_phase(5);", "")
    nld_txt = nld_txt.replace("\n        native_legacy_swap_phase(6);", "")
    phase_edits = [
        ("if(!request || !isValidated(request)){stat(4);return;}",
         "if(!request || !isValidated(request)){stat(4);return;}\n        native_legacy_swap_phase(1);"),
        (new_src_map,
         "native_legacy_swap_phase(4);\n        " + new_src_map),
        (new_src_fls,
         "native_legacy_swap_phase(5);\n        " + new_src_fls + "\n        native_legacy_swap_phase(6);"),
        ("uint64_t stored=UINT64_MAX;",
         "native_legacy_swap_phase(2);\n        uint64_t stored=UINT64_MAX;"),
        ("OSSafeReleaseNULL(source);transferred=true;\n        native_legacy_transfer_observed(kIOReturnSuccess,request,length);",
         "native_legacy_swap_phase(3);\n        OSSafeReleaseNULL(source);transferred=true;\n        native_legacy_transfer_observed(kIOReturnSuccess,request,length);"),
    ]
    for _old, _new in phase_edits:
        if nld_txt.count(_old) != 1:
            raise SystemExit(f"Expected exactly 1 match for phase anchor: {_old!r} (got {nld_txt.count(_old)})")
        nld_txt = nld_txt.replace(_old, _new, 1)
    nld_src.write_text(nld_txt, encoding="utf-8")
    print("+ patched all 6 kickOnce() timing phases in NativeLegacyDisplay.cpp")

    # K60 gpu55: SM8475 DPU 8.1 zero-copy direct scanout (auto-detect active pipes/CTL/boot IOVA/stride).
    # Modeled on menglilongxia/UniXNU-liuqin-ipados27 scripts/build-liuqin-gop-display-27.py.
    # Auto-enables whenever k60_dpu_direct_init() succeeds (native_ufs_dpu_state bit 31 set); no boot-arg needed.
    nld_txt = nld_src.read_text(encoding="utf-8")
    if "directBootStride" not in nld_txt:
        dpu_replacements = [
            (
                '    bool directOn=false,directBoot=true;\n'
                '    static constexpr uint32_t kVig[2]={0x4000,0x6000},kCtlFlush=0x15018,kBootIova=0xb8000000U,kBootStride=0x2fa0;\n'
                '    void startDirect() {\n'
                '        unsigned mode=0;PE_parse_boot_argn("sheng-dpu-scanout",&mode,sizeof(mode));\n'
                '        if(mode<2 || !&native_ufs_dpu_map || !&native_ufs_dpu_state || !(native_ufs_dpu_state>>31) || !primary)return;\n'
                '        IODeviceMemory *memory=IODeviceMemory::withRange(0xae01000,0x8f000);\n'
                '        mdpMap=memory?memory->map(kIOMapAnywhere|kIOMapInhibitCache):nullptr;\n'
                '        if(memory)memory->release();\n'
                '        directPages=static_cast<uint64_t *>(IOMallocData(8192*sizeof(uint64_t)));\n'
                '        IOWorkLoop *loop=getWorkLoop();\n'
                '        latchTimer=loop?IOTimerEventSource::timerEventSource(this,&NativeLegacyDisplay::latchFired):nullptr;\n'
                '        fenceTimer=loop?IOTimerEventSource::timerEventSource(this,&NativeLegacyDisplay::fenceFired):nullptr;\n'
                '        if(!mdpMap || !directPages || !latchTimer || !fenceTimer || loop->addEventSource(fenceTimer)!=kIOReturnSuccess || loop->addEventSource(latchTimer)!=kIOReturnSuccess) {\n'
                '            OSSafeReleaseNULL(mdpMap);OSSafeReleaseNULL(latchTimer);OSSafeReleaseNULL(fenceTimer);\n'
                '            if(directPages){IOFreeData(directPages,8192*sizeof(uint64_t));directPages=nullptr;}\n'
                '            return;\n'
                '        }\n'
                '        mdp=reinterpret_cast<volatile uint32_t *>(mdpMap->getVirtualAddress());\n'
                '        directOn=true;gDirectDisplay=this;\n'
                '    }',
                '    bool directOn=false,directBoot=true;\n'
                '    uint32_t directPipes[4]={0x4000,0x6000,0,0},directPipeDeltas[4]={0,0,0,0};\n'
                '    unsigned directPipeCount=0;\n'
                '    uint32_t directCtlFlush=0x15018,directFlushMask=0x3;\n'
                '    uint32_t directBootIova=0xb8000000U,directBootStride=0x1680;\n'
                '    void startDirect() {\n'
                '        if(!&native_ufs_dpu_map || !&native_ufs_dpu_state || !(native_ufs_dpu_state>>31) || !primary)return;\n'
                '        IODeviceMemory *memory=IODeviceMemory::withRange(0xae01000,0x8f000);\n'
                '        mdpMap=memory?memory->map(kIOMapAnywhere|kIOMapInhibitCache):nullptr;\n'
                '        if(memory)memory->release();\n'
                '        directPages=static_cast<uint64_t *>(IOMallocData(8192*sizeof(uint64_t)));\n'
                '        IOWorkLoop *loop=getWorkLoop();\n'
                '        latchTimer=loop?IOTimerEventSource::timerEventSource(this,&NativeLegacyDisplay::latchFired):nullptr;\n'
                '        fenceTimer=loop?IOTimerEventSource::timerEventSource(this,&NativeLegacyDisplay::fenceFired):nullptr;\n'
                '        if(!mdpMap || !directPages || !latchTimer || !fenceTimer || loop->addEventSource(fenceTimer)!=kIOReturnSuccess || loop->addEventSource(latchTimer)!=kIOReturnSuccess) {\n'
                '            OSSafeReleaseNULL(mdpMap);OSSafeReleaseNULL(latchTimer);OSSafeReleaseNULL(fenceTimer);\n'
                '            if(directPages){IOFreeData(directPages,8192*sizeof(uint64_t));directPages=nullptr;}\n'
                '            return;\n'
                '        }\n'
                '        mdp=reinterpret_cast<volatile uint32_t *>(mdpMap->getVirtualAddress());\n'
                '        PE_Video video={};\n'
                '        if(!PE_current_console(&video) && video.v_baseAddr && video.v_rowBytes) {\n'
                '            directBootIova=uint32_t(video.v_baseAddr);\n'
                '            directBootStride=uint32_t(video.v_rowBytes);\n'
                '        }\n'
                '        static constexpr uint32_t kCandPipes[8]={0x4000,0x6000,0x8000,0xa000,0x24000,0x26000,0x28000,0x2a000};\n'
                '        static constexpr uint32_t kCandBits[8]={1u<<0,1u<<1,1u<<2,1u<<18,1u<<11,1u<<12,1u<<24,1u<<25};\n'
                '        directPipeCount=0;directFlushMask=0;\n'
                '        for(unsigned k=0;k<8 && directPipeCount<4;++k) {\n'
                '            const uint32_t p=kCandPipes[k];\n'
                '            const uint32_t srcSize=mdp[p/4];\n'
                '            const uint32_t src0=mdp[(p+0x14)/4];\n'
                '            const uint32_t stride0=mdp[(p+0x24)/4]&0xffffu;\n'
                '            if(srcSize && stride0==directBootStride && src0>=directBootIova && src0<directBootIova+directBootStride) {\n'
                '                directPipes[directPipeCount]=p;\n'
                '                directPipeDeltas[directPipeCount]=src0-directBootIova;\n'
                '                directFlushMask|=kCandBits[k];\n'
                '                ++directPipeCount;\n'
                '            }\n'
                '        }\n'
                '        directCtlFlush=0x15018;\n'
                '        for(unsigned c=0;c<4;++c) {\n'
                '            const uint32_t ctl=0x15000u+c*0x1000u;\n'
                '            if(mdp[(ctl+0xf4u)/4]){directCtlFlush=ctl+0x18u;break;}\n'
                '        }\n'
                '        if(!directPipeCount || !directFlushMask) {\n'
                '            IOLog("K60-DIRECT: no active pipe matched boot=0x%x stride=%u; staying on copy path\\n",directBootIova,directBootStride);\n'
                '            return;\n'
                '        }\n'
                '        IOLog("K60-DIRECT: ARMED pipes=%u mask=0x%x ctl=0x%x boot=0x%x/%u\\n",\n'
                '               directPipeCount,directFlushMask,directCtlFlush,directBootIova,directBootStride);\n'
                '        directOn=true;gDirectDisplay=this;\n'
                '    }',
            ),
            (
                '    void flip(uint32_t iova,uint32_t stride) {\n'
                '        shownStride=stride;\n'
                '        for(uint32_t vig:kVig){mdp[(vig+0x14)/4]=iova;mdp[(vig+0x24)/4]=stride&0xffff;}\n'
                '        __asm__ volatile("dsb sy" ::: "memory");\n'
                '        mdp[kCtlFlush/4]=0x3;\n'
                '        __asm__ volatile("dsb sy" ::: "memory");\n'
                '    }',
                '    void flip(uint32_t iova,uint32_t stride) {\n'
                '        shownStride=stride;\n'
                '        for(unsigned k=0;k<directPipeCount;++k) {\n'
                '            const uint32_t p=directPipes[k];\n'
                '            mdp[(p+0x14)/4]=iova+directPipeDeltas[k];\n'
                '            mdp[(p+0x24)/4]=stride&0xffff;\n'
                '        }\n'
                '        __asm__ volatile("dsb sy" ::: "memory");\n'
                '        mdp[directCtlFlush/4]=directFlushMask;\n'
                '        __asm__ volatile("dsb sy" ::: "memory");\n'
                '    }',
            ),
            (
                '        gpuTraceEvent(GpuTraceDisplayLatch,0,traceId(latchRequest),mdp[kCtlFlush/4],ns,shownSlot,pendingSlot);\n'
                '        if((mdp[kCtlFlush/4]&0x3) && ns<50000000ull){latchTimer->setTimeoutUS(500);return;}',
                '        gpuTraceEvent(GpuTraceDisplayLatch,0,traceId(latchRequest),mdp[directCtlFlush/4],ns,shownSlot,pendingSlot);\n'
                '        if((mdp[directCtlFlush/4]&directFlushMask) && ns<50000000ull){latchTimer->setTimeoutUS(500);return;}',
            ),
            (
                '    void directToBoot() {\n'
                '        if(!directOn || directBoot)return;\n'
                '        flip(kBootIova,kBootStride);directBoot=true;shownSlot=-1;\n'
                '        native_legacy_direct[8]=native_legacy_direct[8]+1;\n'
                '    }',
                '    void directToBoot() {\n'
                '        if(!directOn || directBoot)return;\n'
                '        flip(directBootIova,directBootStride);directBoot=true;shownSlot=-1;\n'
                '        native_legacy_direct[8]=native_legacy_direct[8]+1;\n'
                '    }',
            ),
        ]
        for _old, _new in dpu_replacements:
            if nld_txt.count(_old) != 1:
                raise SystemExit(f"Expected exactly 1 match for DPU direct anchor (got {nld_txt.count(_old)}): {_old[:80]!r}")
            nld_txt = nld_txt.replace(_old, _new, 1)
        nld_src.write_text(nld_txt, encoding="utf-8")
        print("+ patched DPU 8.1 zero-copy direct scanout into NativeLegacyDisplay.cpp")

    env = {**os.environ, "UNIXNU_XNU_ARCH": "arm64e", "UNIXNU_IOS_VERSION": "27.0",
           "PYTHONPATH": str(scripts)}
    run([sys.executable, scripts / "gen-legacy-display-abi.py"], env=env)
    run([scripts / "build-k60-driver.sh", tree, "NativeLegacyDisplay"], env=env)

    archive = out / "libNativeLegacyDisplay.a"
    if not archive.is_file():
        raise SystemExit("the driver build produced no archive")

    component_obj = out / "NativeLegacyDisplay.o"
    if not component_obj.is_file():
        raise SystemExit("NativeLegacyDisplay.o missing after build")

    # Defer NativeLegacyDisplay's static C++ constructor out of __mod_init_func into
    # __DATA,__k60_disp_init (S_REGULAR) so LegacyDisplayProbe invokes it AFTER
    # com.apple.iokit.IOMobileGraphicsFamily has loaded and initialized its gMetaClass.
    defer_mod_init(component_obj)

    abi = tree / "kits/mondrian/display-abi"
    for name in ("original-bindings", "original-addresses"):
        source = abi / (name + ".S")
        if not source.is_file():
            raise SystemExit(f"Missing required display ABI assembly: {source}")
        obj = out / (name + ".o")
        run(["clang", "-target", "arm64e-apple-ios27.0", "-c", str(source), "-o", str(obj)], env=env)

    probe_src = abi / "LegacyDisplayProbe.cpp"
    if not probe_src.is_file():
        raise SystemExit(f"Missing required display probe: {probe_src}")
    compile_kernel_cpp(tree, probe_src, out / "LegacyDisplayProbe.o", env)

    stub_src = abi / "K60AppleBacklightStub.cpp"
    if not stub_src.is_file():
        raise SystemExit(f"Missing required backlight stub: {stub_src}")
    stub_obj = out / "K60AppleBacklightStub.o"
    compile_kernel_cpp(tree, stub_src, stub_obj, env)
    defer_mod_init(stub_obj)

    dsi_src = abi / "K60DsiBacklight.cpp"
    if not dsi_src.is_file():
        raise SystemExit(f"Missing required DSI backlight transport: {dsi_src}")
    compile_kernel_cpp(tree, dsi_src, out / "K60DsiBacklight.o", env)

    # Check any remaining undefined _native_legacy_* symbols (e.g. optional IOAV/hotplug hooks)
    nm = subprocess.run(["llvm-nm", "-u", str(component_obj)],
                        capture_output=True, text=True, check=True).stdout
    hooks = sorted({line.split()[-1].lstrip("_") for line in nm.splitlines()
                    if "_native_legacy_" in line})
    defined = set()
    for obj in sorted(out.glob("*.o")):
        got = subprocess.run(["llvm-nm", "--defined-only", str(obj)],
                             capture_output=True, text=True, check=True).stdout
        defined |= {line.split()[-1].lstrip("_") for line in got.splitlines() if line.strip()}
    missing_hooks = [h for h in hooks if h not in defined]
    if missing_hooks:
        print("Generating fallback stubs for optional display hooks:", missing_hooks)

    stub = out / "display-no-gpu-trace.c"
    body = [STAGE0_TRACE_STUBS, "typedef unsigned long long u64;"]
    for hook in missing_hooks:
        body.append(f"u64 {hook}(void) {{ return 0; }}")
    stub.write_text("\n".join(body) + "\n", encoding="utf-8")
    run(["clang", "-target", "arm64e-apple-ios27.0", "-c", str(stub),
         "-o", str(out / "display-no-gpu-trace.o")], env=env)

    if archive.exists():
        archive.unlink()
    run(["llvm-ar", "rcs", str(archive), *[str(o) for o in sorted(out.glob("*.o"))]], env=env)
    if args.gpu_probe:
        run([sys.executable, scripts / "build-k60-gpu-probe.py", "--tree", tree,
             "--stage", args.gpu_probe_stage], env=env)
        probe_dir = {
            "gmu": "k60-gpu-probe",
            "cp": "k60-gpu-probe-cp",
            "client": "k60-gpu-probe-client",
        }[args.gpu_probe_stage]
        probe_objects = sorted((tree / "build" / probe_dir).glob("*.o"))
        if not probe_objects:
            raise SystemExit("GPU probe produced no objects")
        run(["llvm-ar", "rcs", str(archive), *map(str, probe_objects)], env=env)
    shutil.copyfile(archive, out / "libNativeLegacyDisplay.late.a")
    run([sys.executable, scripts / "write-display-report.py", tree], env=env)


if __name__ == "__main__":
    main()
