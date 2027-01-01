#pragma once
#ifdef __OBJC__
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>

#ifndef NM_IOS16_METAL_SHIM_DEFINED
#define NM_IOS16_METAL_SHIM_DEFINED

/* Official iOS 17-27 / Metal 3.1-4 enum & protocol declarations missing from iPhoneOS16.5.sdk. */
typedef NS_ENUM(NSUInteger, MTLBindingAccess) {
    MTLBindingAccessReadOnly  = 0,
    MTLBindingAccessReadWrite = 1,
    MTLBindingAccessWriteOnly = 2,
};

typedef NS_ENUM(NSUInteger, MTLBufferSparseTier) {
    MTLBufferSparseTierNone = 0,
};

typedef NS_ENUM(NSUInteger, MTLTextureSparseTier) {
    MTLTextureSparseTierNone = 0,
};

typedef NS_ENUM(NSUInteger, MTLShaderValidation) {
    MTLShaderValidationDefault  = 0,
    MTLShaderValidationEnabled  = 1,
    MTLShaderValidationDisabled = 2,
};

static const MTLDataType MTLDataTypeBFloat  = (MTLDataType)121;
static const MTLDataType MTLDataTypeBFloat2 = (MTLDataType)122;
static const MTLDataType MTLDataTypeBFloat3 = (MTLDataType)123;
static const MTLDataType MTLDataTypeBFloat4 = (MTLDataType)124;

static const MTLLanguageVersion MTLLanguageVersion3_1 = (MTLLanguageVersion)((3 << 16) + 1);
static const NSUInteger MTLAttributeStrideStatic = NSUIntegerMax;

#define MTLBarrierScopeRenderTargets ((MTLBarrierScope)(1UL << 2))
#define MTLResourceStorageModeManaged ((MTLResourceOptions)(1UL << MTLResourceStorageModeShift))

@protocol MTLAllocation <NSObject>
@property (readonly) NSUInteger allocatedSize;
@end

@protocol MTLResidencySet <NSObject>
@property (readonly) id<MTLDevice> device;
@property (copy, readonly, nullable) NSString *label;
@property (readonly) uint64_t allocatedSize;
@property (readonly) NSUInteger allocationCount;
@property (readonly, copy) NSArray<id<MTLAllocation>> *allAllocations;
- (void)requestResidency;
- (void)endResidency;
- (void)addAllocation:(id<MTLAllocation>)allocation;
- (void)addAllocations:(const id<MTLAllocation> _Nonnull __unsafe_unretained * _Nonnull)allocations count:(NSUInteger)count;
- (void)removeAllocation:(id<MTLAllocation>)allocation;
- (void)removeAllocations:(const id<MTLAllocation> _Nonnull __unsafe_unretained * _Nonnull)allocations count:(NSUInteger)count;
- (void)removeAllAllocations;
- (BOOL)containsAllocation:(id<MTLAllocation>)allocation;
- (void)commit;
@end

@interface MTLResidencySetDescriptor : NSObject <NSCopying>
@property (copy, nullable, nonatomic) NSString *label;
@property (nonatomic) NSUInteger initialCapacity;
@end

@interface MTLFunctionReflection : NSObject
@property (readonly, nullable) NSArray<id<MTLBinding>> *bindings;
@property (readonly, nullable) NSArray<id<MTLBinding>> *userAnnotation;
@end

@protocol MTLCommandBuffer;
@interface NSObject (NMV2ResidencyFwd)
- (void)useResidencySet:(id<MTLResidencySet>)residencySet;
@end

#endif /* NM_IOS16_METAL_SHIM_DEFINED */
#endif /* __OBJC__ */
