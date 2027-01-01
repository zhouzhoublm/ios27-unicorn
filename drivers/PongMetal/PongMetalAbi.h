/* SPDX-License-Identifier: MIT */
#pragma once
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#include <stdlib.h>
#include <string.h>

/* Actual20G81 metadata, described by describe-pong-metal-abi.py: _MTLDevice
 * extent528, not Sheng21H461's536. No private superclass ivars are written.
 * New methods use the target's own Objective-C dispatch and public Metal ABI.
 */
static unsigned PongMetalDeviceAbiCheck(Class base)
{
    unsigned fail = 0;
    if (!base) return 0x80u;
    /* iOS 16.6.1 (20G81) _MTLDevice is 528 bytes; iOS 27.0.1 (24A446) differs.
     * No private superclass ivars are written; only check non-trivial extent and
     * the four superclass selectors that Metal dispatch invokes. */
    if (class_getInstanceSize(base) < 256) fail |= 0x40u;
    const struct {const char *name,*result,*argument; unsigned bit;} expected[]={
        {"initWithAcceleratorPort:","@","I",1u},
        {"initLimits","v",nullptr,2u},
        {"initFeatureQueries","v",nullptr,4u},
        {"initGPUFamilySupport","v",nullptr,8u}
    };
    for (const auto &row:expected) {
        Method method=class_getInstanceMethod(base,sel_registerName(row.name));
        if (!method || method_getNumberOfArguments(method)!=(row.argument?3u:2u)) { fail |= row.bit; continue; }
        char *result=method_copyReturnType(method);
        char *argument=row.argument?method_copyArgumentType(method,2):nullptr;
        bool good=result && !strcmp(result,row.result) &&
            (!row.argument || (argument && !strcmp(argument,row.argument)));
        free(result);free(argument);
        if (!good) fail |= row.bit;
    }
    return fail;
}

static bool PongMetalDeviceAbiAvailable(Class base)
{
    return PongMetalDeviceAbiCheck(base) == 0;
}
