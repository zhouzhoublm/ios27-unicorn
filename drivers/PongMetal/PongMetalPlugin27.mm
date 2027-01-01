/* SPDX-License-Identifier: MIT
 * iOS 27.0.1 (24A446, arm64e) stock Metal discovery plugin for Adreno 730 (0x07030002).
 * Loaded via IOAcceleratorES -> MetalPluginName ("NativeAdrenoMetal") -> NSPrincipalClass.
 * Talks to PongAdrenoUserClient (ABI v1) over the 'NTNL' tunnel (open type 0x4147).
 */
#import <Foundation/Foundation.h>
#import <CoreFoundation/CoreFoundation.h>
#import <Metal/Metal.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <initializer_list>
#include <mach/mach.h>
#include <pwd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/sysctl.h>
#include <unistd.h>
#include "NativeBridgeMetalFrontend.h"
#include "NativeAdrenoABI.h"

#define K60_TUNNEL_MAGIC 0x4e544e4cu
#define K60_TUNNEL_LOG_MAGIC 0x4e544c47u

@interface _MTLDevice : NSObject
@end
@interface NativeAdrenoMetalDevice : _MTLDevice
- (id)initWithAcceleratorPort:(unsigned)port;
@end

namespace {
using OpenFn = kern_return_t (*)(unsigned, mach_port_t, unsigned, unsigned *);
using CloseFn = kern_return_t (*)(unsigned);
using CallFn = kern_return_t (*)(unsigned, unsigned, const void *, size_t, void *, size_t *);
using RegistryFn = kern_return_t (*)(unsigned, uint64_t *);

static id gDevice = nil;
static unsigned gLogConn = 0;
static void *gIOKit = nullptr;
static OpenFn gOpen = nullptr;
static CloseFn gClose = nullptr;
static CallFn gCall = nullptr;
static RegistryFn gRegistry = nullptr;

static void mark(unsigned port, uint16_t code) {
    if (!port || !gOpen || !gClose) return;
    unsigned c = 0;
    (void)gOpen(port, mach_task_self(), 0x41470000u | code, &c);
    if (c) gClose(c);
}

static void logMsg(const char *msg) {
    if (!msg) return;
    char line[240];
    int n = snprintf(line, sizeof(line), "[%s] %s", getprogname() ?: "?", msg);
    if (n <= 0) return;
    size_t len = size_t(n < (int)sizeof(line) ? n : (int)sizeof(line) - 1);
    if (gLogConn && gCall) {
        uint8_t pkt[244];
        uint32_t magic = K60_TUNNEL_LOG_MAGIC;
        memcpy(pkt, &magic, 4);
        size_t copy = len < 236 ? len : 236;
        if (copy < 4) copy = 4;
        memset(pkt + 4, 0, copy);
        memcpy(pkt + 4, line, len < copy ? len : copy);
        size_t outSz = 0;
        (void)gCall(gLogConn, 0, pkt, 4 + copy, nullptr, &outSz);
    }
    char errLine[260];
    int en = snprintf(errLine, sizeof(errLine), "K60-METAL27: %s\n", line);
    if (en > 0) (void)write(2, errLine, size_t(en < (int)sizeof(errLine) ? en : (int)sizeof(errLine) - 1));
}

static void uncaughtHandler(NSException *ex) {
    if (!ex) return;
    NSString *msg = [NSString stringWithFormat:@"EXC %@: %@", ex.name ?: @"?", ex.reason ?: @"?"];
    logMsg(msg.UTF8String);
    NSArray<NSString *> *syms = ex.callStackSymbols;
    for (NSUInteger i = 0; i < syms.count && i < 6; i++) {
        NSString *f = [NSString stringWithFormat:@"  #%lu %@", (unsigned long)i, syms[i]];
        logMsg(f.UTF8String);
    }
}

static void missingSelector(const char *type, const char *selector) {
    if (type && (!strcmp(type, "FAIL") || !strcmp(type, "LOG"))) {
        static unsigned errCount = 0;
        if (__atomic_fetch_add(&errCount, 1, __ATOMIC_RELAXED) >= 128) return;
        char msg[240];
        snprintf(msg, sizeof(msg), "%s %.220s", type, selector ?: "?");
        logMsg(msg);
        return;
    }
    static unsigned count = 0;
    if (__atomic_fetch_add(&count, 1, __ATOMIC_RELAXED) >= 32) return;
    char msg[256];
    snprintf(msg, sizeof(msg), "missing %.80s %.120s", type ?: "?", selector ?: "?");
    logMsg(msg);
}

static bool loadIOKit() {
    if (gIOKit) return true;
    gIOKit = dlopen("/System/Library/Frameworks/IOKit.framework/IOKit", RTLD_NOW | RTLD_LOCAL);
    if (!gIOKit) return false;
    gOpen = (OpenFn)dlsym(gIOKit, "IOServiceOpen");
    gClose = (CloseFn)dlsym(gIOKit, "IOServiceClose");
    gCall = (CallFn)dlsym(gIOKit, "IOConnectCallStructMethod");
    gRegistry = (RegistryFn)dlsym(gIOKit, "IORegistryEntryGetRegistryEntryID");
    return gOpen && gClose && gCall && gRegistry;
}

static kern_return_t tunnelCall(unsigned conn, uint32_t method, void *out, size_t outSize) {
    const uint32_t hdr[2] = {K60_TUNNEL_MAGIC, method};
    size_t got = outSize;
    kern_return_t kr = gCall(conn, 0, hdr, sizeof(hdr), out, &got);
    if (kr != KERN_SUCCESS || got != outSize) return kr ? kr : (kern_return_t)0xe00002c2u;
    return KERN_SUCCESS;
}

static bool selectedClient() {
    const char *process = getprogname();
    if (!process || !*process) return false;
    for (const char *dir : {"/System/Library/Extensions", "/private/var/ngpu/addons"}) {
        char pubPath[256], cliPath[256];
        snprintf(pubPath, sizeof(pubPath), "%s/NativeAdrenoMetal.publish", dir);
        snprintf(cliPath, sizeof(cliPath), "%s/NativeAdrenoMetal.clients", dir);
        struct stat st = {};
        if (lstat(pubPath, &st) || !S_ISREG(st.st_mode)) continue;
        FILE *f = fopen(pubPath, "r");
        if (!f) continue;
        const bool publish = (fgetc(f) == '1');
        fclose(f);
        if (!publish) return false;
        f = fopen(cliPath, "r");
        if (!f) continue;
        char line[128];
        bool ok = false;
        while (fgets(line, sizeof(line), f)) {
            line[strcspn(line, "\r\n")] = 0;
            if (!strcmp(line, "*") || !strcmp(line, process)) {
                ok = true;
                break;
            }
        }
        fclose(f);
        return ok;
    }
    return false;
}

static bool checkBackend(unsigned port, uint64_t *registryID) {
    char version[64] = {};
    size_t vlen = sizeof(version);
    if (sysctlbyname("kern.osversion", version, &vlen, nullptr, 0) || strcmp(version, "24A446")) {
        logMsg("guest osversion is not 24A446");
        return false;
    }
    if (!gLogConn) {
        unsigned logC = 0;
        if (gOpen(port, mach_task_self(), 0x4148u, &logC) == KERN_SUCCESS && logC) {
            gLogConn = logC;
            NSSetUncaughtExceptionHandler(uncaughtHandler);
        }
    }
    unsigned conn = 0;
    kern_return_t kr = gOpen(port, mach_task_self(), 0x4147u, &conn);
    if (kr != KERN_SUCCESS || !conn) {
        logMsg("IOServiceOpen(0x4147) refused");
        return false;
    }
    if (!gLogConn) {
        gLogConn = conn;
        NSSetUncaughtExceptionHandler(uncaughtHandler);
        conn = 0;
    }
    unsigned c = conn ? conn : gLogConn;
    const uint32_t probe[2] = {K60_TUNNEL_MAGIC, 0xffffffffu};
    kr = gCall(c, 0, probe, sizeof(probe), nullptr, nullptr);
    NativeAdrenoAbiParams params = {};
    NativeAdrenoAbiDeviceInfo info = {};
    NativeAdrenoAbiStatus status = {};
    if (kr == KERN_SUCCESS) kr = tunnelCall(c, NativeAdrenoMethodQuery, &params, sizeof(params));
    if (kr == KERN_SUCCESS) kr = tunnelCall(c, NativeAdrenoMethodGetDeviceInfo, &info, sizeof(info));
    if (kr == KERN_SUCCESS) kr = tunnelCall(c, NativeAdrenoMethodGetStatus, &status, sizeof(status));
    if (conn) gClose(conn);
    if (kr != KERN_SUCCESS || params.abi_version != NativeAdrenoAbiVersion ||
        info.chip_id != 0x07030002u || !info.va_size || status.faults) {
        logMsg("ABI/hardware prerequisites failed");
        return false;
    }
    return gRegistry(port, registryID) == KERN_SUCCESS && *registryID != 0;
}

static id openDevice(unsigned port) {
    uint64_t registryID = 0;
    if (!checkBackend(port, &registryID)) return nil;
    Dl_info loc = {};
    if (!dladdr(reinterpret_cast<const void *>(&openDevice), &loc) || !loc.dli_fname) return nil;
    NSString *loader = [[@(loc.dli_fname) stringByDeletingLastPathComponent]
        stringByAppendingPathComponent:@"libvulkan_freedreno.dylib"];
    if (access(loader.fileSystemRepresentation, R_OK) != 0) {
        mark(port, 0x68f1);
        logMsg("libvulkan_freedreno.dylib missing");
        return nil;
    }
    mark(port, 0x6801);
    setenv("TU_DARWIN_SERVICE", "IOAcceleratorES", 1);
    setenv("TU_DARWIN_OPEN_TYPE", "0x4147", 1);
    setenv("TU_DEBUG", "sysmem,nocb", 1);
    setenv("PONG_IOSURFACE_PADDING", "1", 1);
    setenv("CA_DISABLE_FRAMEBUFFER_COMPRESSION", "1", 1);
    CFPreferencesSetAppValue(CFSTR("CAEnableDeepFramebuffer"), kCFBooleanFalse, kCFPreferencesCurrentApplication);
    CFPreferencesSetAppValue(CFSTR("CAEnableFramebufferCompression"), kCFBooleanFalse, kCFPreferencesCurrentApplication);
    CFPreferencesSetAppValue(CFSTR("CAEnableIOSurfaceCompression"), kCFBooleanFalse, kCFPreferencesCurrentApplication);

    NSString *proc = [NSProcessInfo processInfo].processName;
    NSMutableArray<NSString *> *caches = [NSMutableArray new];
    if (const struct passwd *pw = getpwuid(getuid()); pw && pw->pw_dir && pw->pw_dir[0])
        [caches addObject:[@(pw->pw_dir) stringByAppendingPathComponent:
            [NSString stringWithFormat:@"Library/Caches/com.apple.%@/NativeAdrenoMetal", proc]]];
    for (int key : {_CS_DARWIN_USER_CACHE_DIR, _CS_DARWIN_USER_TEMP_DIR}) {
        char path[1024] = {};
        if (confstr(key, path, sizeof(path)) && path[0])
            [caches addObject:[@(path) stringByAppendingPathComponent:@"NativeAdrenoMetal"]];
    }
    [caches addObject:[@"/tmp/NativeAdrenoMetal" stringByAppendingPathComponent:proc]];

    Class base = objc_getClass("_MTLDevice");
    {
        char sz[64];
        snprintf(sz, sizeof(sz), "_MTLDevice size=%zu", base ? class_getInstanceSize(base) : 0);
        logMsg(sz);
    }
    mark(port, (uint16_t)(0x6900u | ((base ? class_getInstanceSize(base) : 0) & 0xffu)));
    id result = nil;
    int tried = 0;
    for (NSString *cache in caches) {
        NSError *err = nil;
        if (![[NSFileManager defaultManager] createDirectoryAtPath:cache
                withIntermediateDirectories:YES attributes:nil error:&err] ||
            access(cache.fileSystemRepresentation, W_OK) != 0)
            continue;
        tried++;
        mark(port, (uint16_t)(0x6820u | (tried & 0xfu)));
        @try {
            result = native_bridge_metal_open(loader.fileSystemRepresentation,
                cache.fileSystemRepresentation, registryID, missingSelector);
        } @catch (NSException *ex) {
            mark(port, 0x68fe);
            logMsg([[NSString stringWithFormat:@"exception: %@", ex] UTF8String]);
            return nil;
        }
        if (result) break;
    }
    if (!result) {
        mark(port, (uint16_t)(0x6830u | (tried ? (native_bridge_metal_last_open_step() & 0xf) : 0xf)));
        mark(port, 0x68f2);
        logMsg("native_bridge_metal_open returned nil");
        return nil;
    }
    mark(port, 0x6802);
    logMsg("Metal device created via Turnip A730");
    if (!strcmp(getprogname() ?: "", "backboardd")) {
        for (unsigned sec : {1u, 5u, 20u, 60u, 120u, 180u, 240u, 300u, 360u, 420u, 480u, 540u}) {
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, int64_t(sec) * NSEC_PER_SEC),
                dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
                    char status[240] = {};
                    native_bridge_metal_status(status, sizeof(status));
                    logMsg(status);
                    char fmts[160] = {};
                    native_bridge_metal_formats(fmts, sizeof(fmts));
                    logMsg(fmts);
                    uint64_t work[10] = {};
                    if (native_bridge_metal_work_stats(work)) {
                        char wline[160] = {};
                        snprintf(wline, sizeof(wline), "vkpipe n=%llu fail=%llu hit=%llu miss=%llu msg=%llu/%llu",
                            (unsigned long long)work[0], (unsigned long long)work[4],
                            (unsigned long long)work[7], (unsigned long long)work[8],
                            (unsigned long long)work[5], (unsigned long long)work[6]);
                        logMsg(wline);
                    }
                    if (sec >= 60u) {
                        char telem[2048] = {};
                        native_bridge_metal_telemetry(telem, sizeof(telem));
                        unsigned kSeen = 0, eSeen = 0;
                        for (char *p = telem, *nl; *p; p = nl) {
                            nl = strchr(p, '\n');
                            if (nl) *nl++ = 0; else nl = p + strlen(p);
                            if (p[0] == 'T' || p[0] == 'G' || p[0] == 'J' || p[0] == 'V') logMsg(p);
                            else if (p[0] == 'K' && kSeen < 8) { kSeen++; logMsg(p); }
                            else if (p[0] == 'E' && eSeen < 4) { eSeen++; logMsg(p); }
                        }
                    }
                });
        }
    }
    return result;
}
} // namespace

@implementation NativeAdrenoMetalDevice
- (id)initWithAcceleratorPort:(unsigned)port {
    self = [super init];
    if (!self || !port || !loadIOKit() || !selectedClient()) return nil;
    mark(port, 0x6800);
    @synchronized ([NativeAdrenoMetalDevice class]) {
        if (!gDevice) {
            gDevice = openDevice(port);
            if (gDevice) mark(port, 0x6803);
        }
        return gDevice;
    }
}
@end
