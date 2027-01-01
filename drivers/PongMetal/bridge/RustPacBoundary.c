/* SPDX-License-Identifier: MIT
 * arm64e PAC boundary for Rust staticlib objects (libpong_metal_bridge_pac.a).
 *
 * rustc's arm64e-apple-ios emits plain blr/br for indirect calls. rust-pac-rewrite.py
 * redirects those inside Rust objects to _nmb_pac_call_xN (xpaci xN; br xN).
 * Callback-taking libSystem imports are redirected via llvm-objcopy to _nmb_pac_*
 * wrappers here so libSystem always receives genuinely PAC-signed C pointers.
 */
#include <dlfcn.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <mach-o/dyld.h>
#include <ptrauth.h>
#include <unwind.h>

/* 30 stripping trampolines for x0..x29, matching scripts/rust-pac-rewrite.py. */
#define TRAMP(n) \
    __asm__(".text\n.p2align 2\n.globl _nmb_pac_call_x" #n "\n" \
            "_nmb_pac_call_x" #n ":\n" \
            "  xpaci x" #n "\n" \
            "  br x" #n "\n")

TRAMP(0);  TRAMP(1);  TRAMP(2);  TRAMP(3);  TRAMP(4);
TRAMP(5);  TRAMP(6);  TRAMP(7);  TRAMP(8);  TRAMP(9);
TRAMP(10); TRAMP(11); TRAMP(12); TRAMP(13); TRAMP(14);
TRAMP(15); TRAMP(16); TRAMP(17); TRAMP(18); TRAMP(19);
TRAMP(20); TRAMP(21); TRAMP(22); TRAMP(23); TRAMP(24);
TRAMP(25); TRAMP(26); TRAMP(27); TRAMP(28); TRAMP(29);

static inline void *sign_fn(void *fn) {
    if (!fn) return NULL;
    void *raw = ptrauth_strip(fn, ptrauth_key_asia);
    return ptrauth_sign_unauthenticated(raw, ptrauth_key_asia, 0);
}

void *nmb_pac_sign_fn(void *fn) {
    return sign_fn(fn);
}

int nmb_pac_pthread_create(pthread_t *thread, const pthread_attr_t *attr,
                           void *(*start_routine)(void *), void *arg) {
    return pthread_create(thread, attr, (void *(*)(void *))sign_fn((void *)start_routine), arg);
}

void nmb_pac_tlv_atexit(void (*dtor)(void *), void *arg) {
    _tlv_atexit((void (*)(void *))sign_fn((void *)dtor), arg);
}

int nmb_pac_atexit(void (*fn)(void)) {
    return atexit((void (*)(void))sign_fn((void *)fn));
}

void nmb_pac_dyld_register_func_for_add_image(void (*fn)(const struct mach_header *, intptr_t)) {
    _dyld_register_func_for_add_image((void (*)(const struct mach_header *, intptr_t))sign_fn((void *)fn));
}

_Unwind_Reason_Code nmb_pac_Unwind_Backtrace(_Unwind_Trace_Fn trace, void *ctx) {
    return _Unwind_Backtrace((_Unwind_Trace_Fn)sign_fn((void *)trace), ctx);
}

void *nmb_pac_dlsym(void *handle, const char *symbol) {
    return dlsym(handle, symbol);
}
