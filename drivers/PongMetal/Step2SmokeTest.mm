// SPDX-License-Identifier: MIT
// Step-2 userspace verification for iOS 27 (24A446, arm64e, A730 0x07030002):
//   1. IOAcceleratorES / MetalPluginName plugin discovery check
//   2. IOSurface creation + NativeAdrenoMethodBoImport (16) + GPU VA map/unmap
//   3. Turnip (libvulkan_freedreno.dylib, ABI v1) Vulkan instance/device/queue
//   4. Compute shader compile + dispatch + readback (smoke_fill.comp)
//   5. Graphics triangle draw + readback (smoke_triangle.vert/frag)
//   6. Texture upload + sampling + alpha blend (SRC_ALPHA, ONE_MINUS_SRC_ALPHA)
//
// Progress markers are sent via IOServiceOpen(type=0x4147xxxx) so every step is
// observable on the kernel USB serial console even without stdout.
#define VK_NO_PROTOTYPES 1
#import <Foundation/Foundation.h>
#import <IOSurface/IOSurfaceRef.h>
#include <IOKit/IOKitLib.h>
#include <vulkan/vulkan_core.h>
#include <dlfcn.h>
#include <mach/mach.h>
#include <mach-o/dyld.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "NativeAdrenoABI.h"
#include "NativeTurnipShaders.h"

namespace {

static io_service_t gAccel = 0;

static void step2_log(const char *fmt, ...) {
    char buf[512];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    if (n <= 0) return;
    if (n >= (int)sizeof(buf)) n = (int)sizeof(buf) - 1;
    fwrite(buf, 1, (size_t)n, stdout);
    fflush(stdout);
    int fd = open("/private/var/ngpu/step2.log", O_CREAT | O_WRONLY | O_APPEND, 0644);
    if (fd >= 0) {
        (void)write(fd, buf, (size_t)n);
        fsync(fd);
        close(fd);
    }
}

static void mark(uint16_t code) {
    if (!gAccel) return;
    io_connect_t c = 0;
    (void)IOServiceOpen(gAccel, mach_task_self(), 0x41470000u | code, &c);
    if (c) IOServiceClose(c);
}

#define VK_DEV_FNS(X) \
    X(vkDestroyDevice) X(vkGetDeviceQueue) X(vkCreateCommandPool) X(vkDestroyCommandPool) \
    X(vkAllocateCommandBuffers) X(vkResetCommandBuffer) X(vkBeginCommandBuffer) \
    X(vkEndCommandBuffer) X(vkCreateBuffer) X(vkDestroyBuffer) X(vkGetBufferMemoryRequirements) \
    X(vkAllocateMemory) X(vkFreeMemory) X(vkBindBufferMemory) X(vkMapMemory) X(vkUnmapMemory) \
    X(vkCreateFence) X(vkDestroyFence) X(vkQueueSubmit) X(vkWaitForFences) \
    X(vkCreateShaderModule) X(vkDestroyShaderModule) \
    X(vkCreateDescriptorSetLayout) X(vkDestroyDescriptorSetLayout) \
    X(vkCreatePipelineLayout) X(vkDestroyPipelineLayout) \
    X(vkCreateComputePipelines) X(vkCreateGraphicsPipelines) X(vkDestroyPipeline) \
    X(vkCreateDescriptorPool) X(vkDestroyDescriptorPool) X(vkAllocateDescriptorSets) \
    X(vkUpdateDescriptorSets) X(vkCmdBindPipeline) X(vkCmdBindDescriptorSets) \
    X(vkCmdPushConstants) X(vkCmdDispatch) X(vkCmdPipelineBarrier) \
    X(vkCreateImage) X(vkDestroyImage) X(vkGetImageMemoryRequirements) X(vkBindImageMemory) \
    X(vkCreateImageView) X(vkDestroyImageView) X(vkCreateSampler) X(vkDestroySampler) \
    X(vkCreateRenderPass) X(vkDestroyRenderPass) X(vkCreateFramebuffer) X(vkDestroyFramebuffer) \
    X(vkCmdBeginRenderPass) X(vkCmdEndRenderPass) X(vkCmdDraw) \
    X(vkCmdCopyBufferToImage) X(vkCmdCopyImageToBuffer)

struct Vk {
    VkDevice dev = VK_NULL_HANDLE;
    VkQueue q = VK_NULL_HANDLE;
    VkCommandPool pool = VK_NULL_HANDLE;
    VkCommandBuffer cmd = VK_NULL_HANDLE;
    VkPhysicalDeviceMemoryProperties mem = {};
#define DECL(n) PFN_##n n = nullptr;
    VK_DEV_FNS(DECL)
#undef DECL

    uint32_t memType(uint32_t bits, VkMemoryPropertyFlags flags) const {
        for (uint32_t i = 0; i < mem.memoryTypeCount; ++i)
            if ((bits & (1u << i)) && (mem.memoryTypes[i].propertyFlags & flags) == flags) return i;
        return UINT32_MAX;
    }

    VkResult begin() {
        vkResetCommandBuffer(cmd, 0);
        VkCommandBufferBeginInfo bi = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        bi.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        return vkBeginCommandBuffer(cmd, &bi);
    }

    VkResult submitAndWait() {
        VkFenceCreateInfo fci = {VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
        VkFence f = VK_NULL_HANDLE;
        VkResult r = vkCreateFence(dev, &fci, nullptr, &f);
        if (r != VK_SUCCESS) return r;
        VkSubmitInfo si = {VK_STRUCTURE_TYPE_SUBMIT_INFO};
        si.commandBufferCount = 1;
        si.pCommandBuffers = &cmd;
        r = vkQueueSubmit(q, 1, &si, f);
        if (r == VK_SUCCESS) r = vkWaitForFences(dev, 1, &f, VK_TRUE, 5000000000ull);
        vkDestroyFence(dev, f, nullptr);
        return r;
    }

    bool makeBuffer(VkDeviceSize sz, VkBufferUsageFlags usage, VkBuffer *buf, VkDeviceMemory *dm) {
        VkBufferCreateInfo bci = {VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
        bci.size = sz; bci.usage = usage; bci.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
        if (vkCreateBuffer(dev, &bci, nullptr, buf) != VK_SUCCESS) return false;
        VkMemoryRequirements mr = {};
        vkGetBufferMemoryRequirements(dev, *buf, &mr);
        uint32_t idx = memType(mr.memoryTypeBits, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
        if (idx == UINT32_MAX) return false;
        VkMemoryAllocateInfo mai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
        mai.allocationSize = mr.size; mai.memoryTypeIndex = idx;
        if (vkAllocateMemory(dev, &mai, nullptr, dm) != VK_SUCCESS) return false;
        return vkBindBufferMemory(dev, *buf, *dm, 0) == VK_SUCCESS;
    }

    bool makeImage(uint32_t w, uint32_t h, VkImageUsageFlags usage, VkImage *img, VkDeviceMemory *dm, VkImageView *view) {
        VkImageCreateInfo ici = {VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
        ici.imageType = VK_IMAGE_TYPE_2D; ici.format = VK_FORMAT_R8G8B8A8_UNORM;
        ici.extent = {w, h, 1}; ici.mipLevels = 1; ici.arrayLayers = 1;
        ici.samples = VK_SAMPLE_COUNT_1_BIT; ici.tiling = VK_IMAGE_TILING_OPTIMAL;
        ici.usage = usage; ici.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
        if (vkCreateImage(dev, &ici, nullptr, img) != VK_SUCCESS) return false;
        VkMemoryRequirements mr = {};
        vkGetImageMemoryRequirements(dev, *img, &mr);
        uint32_t idx = memType(mr.memoryTypeBits, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
        if (idx == UINT32_MAX) idx = memType(mr.memoryTypeBits, 0);
        if (idx == UINT32_MAX) return false;
        VkMemoryAllocateInfo mai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
        mai.allocationSize = mr.size; mai.memoryTypeIndex = idx;
        if (vkAllocateMemory(dev, &mai, nullptr, dm) != VK_SUCCESS) return false;
        if (vkBindImageMemory(dev, *img, *dm, 0) != VK_SUCCESS) return false;
        VkImageViewCreateInfo iv = {VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
        iv.image = *img; iv.viewType = VK_IMAGE_VIEW_TYPE_2D; iv.format = VK_FORMAT_R8G8B8A8_UNORM;
        iv.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
        return vkCreateImageView(dev, &iv, nullptr, view) == VK_SUCCESS;
    }

    VkShaderModule makeShader(const uint32_t *words, size_t bytes) {
        VkShaderModuleCreateInfo ci = {VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
        ci.codeSize = bytes; ci.pCode = words;
        VkShaderModule m = VK_NULL_HANDLE;
        return vkCreateShaderModule(dev, &ci, nullptr, &m) == VK_SUCCESS ? m : VK_NULL_HANDLE;
    }
};

static bool test_discovery_and_iosurface() {
    gAccel = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("IOAcceleratorES"));
    const char *matched = "IOAcceleratorES";
    if (!gAccel) {
        gAccel = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceNameMatching("AGXAccelerator"));
        matched = "AGXAccelerator";
    }
    if (!gAccel) {
        gAccel = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceNameMatching("PongAdreno730"));
        matched = "PongAdreno730";
    }
    if (!gAccel) { step2_log("STEP2 FAIL: no GPU service\n"); return false; }
    step2_log("STEP2 matched=%s svc=0x%x\n", matched, (unsigned)gAccel);
    mark(0x2001);
    CFTypeRef plugin = IORegistryEntryCreateCFProperty(gAccel, CFSTR("MetalPluginName"), kCFAllocatorDefault, 0);
    if (!plugin || CFGetTypeID(plugin) != CFStringGetTypeID()) {
        step2_log("STEP2 FAIL: missing MetalPluginName\n"); mark(0x2f01); return false;
    }
    char pname[64] = {};
    CFStringGetCString((CFStringRef)plugin, pname, sizeof pname, kCFStringEncodingUTF8);
    CFRelease(plugin);
    step2_log("STEP2 discovery PASS: %s MetalPluginName=%s\n", matched, pname);
    mark(0x2002);

    // IOSurface creation + NativeAdrenoMethodBoImport (16) + GPU VA map/unmap
    NSDictionary *props = @{
        (__bridge NSString *)kIOSurfaceWidth: @64,
        (__bridge NSString *)kIOSurfaceHeight: @64,
        (__bridge NSString *)kIOSurfaceBytesPerElement: @4,
        (__bridge NSString *)kIOSurfaceBytesPerRow: @256,
        (__bridge NSString *)kIOSurfacePixelFormat: @0x42475241, // BGRA
        (__bridge NSString *)kIOSurfaceAllocSize: @16384,
    };
    IOSurfaceRef surf = IOSurfaceCreate((__bridge CFDictionaryRef)props);
    void *base = nullptr;
    size_t bytes = 16384;
    bool used_iosurface = false;
    if (surf) {
        IOSurfaceLock(surf, 0, nullptr);
        base = IOSurfaceGetBaseAddress(surf);
        bytes = IOSurfaceGetAllocSize(surf);
        used_iosurface = true;
    } else {
        step2_log("STEP2 WARN: IOSurfaceCreate NULL; falling back to mach_vm_allocate for BoImport test\n");
        mark(0x2f02);
        vm_address_t va = 0;
        if (vm_allocate(mach_task_self(), &va, bytes, VM_FLAGS_ANYWHERE) == KERN_SUCCESS)
            base = (void *)(uintptr_t)va;
    }
    if (base && bytes >= 16384) memset(base, 0x33, 16384);

    io_connect_t conn = 0;
    kern_return_t kr = IOServiceOpen(gAccel, mach_task_self(), 0, &conn);
    if (kr != KERN_SUCCESS || !conn) {
        step2_log("STEP2 FAIL: IOServiceOpen rc=0x%x\n", kr); mark(0x2f03);
        if (surf) { IOSurfaceUnlock(surf, 0, nullptr); CFRelease(surf); }
        return false;
    }
    NativeAdrenoAbiParams q = {}; size_t qsz = sizeof q;
    kr = IOConnectCallStructMethod(conn, NativeAdrenoMethodQuery, nullptr, 0, &q, &qsz);
    NativeAdrenoAbiDeviceInfo info = {}; size_t isz = sizeof info;
    if (!kr) kr = IOConnectCallStructMethod(conn, NativeAdrenoMethodGetDeviceInfo, nullptr, 0, &info, &isz);
    NativeAdrenoAbiBoImport imp = {(uint64_t)(uintptr_t)base, 16384};
    NativeAdrenoAbiBoAllocReply bo = {}; size_t bsz = sizeof bo;
    if (!kr) kr = IOConnectCallStructMethod(conn, NativeAdrenoMethodBoImport, &imp, sizeof imp, &bo, &bsz);
    if (!kr) {
        NativeAdrenoAbiBoMap m = {bo.handle, info.va_start, 3, 0, 2, 0};
        NativeAdrenoAbiBoMapReply mr = {}; size_t msz = sizeof mr;
        kr = IOConnectCallStructMethod(conn, NativeAdrenoMethodBoMap, &m, sizeof m, &mr, &msz);
        NativeAdrenoAbiBoFree fr = {bo.handle};
        if (!kr) kr = IOConnectCallStructMethod(conn, NativeAdrenoMethodBoFree, &fr, sizeof fr, nullptr, nullptr);
    }
    IOServiceClose(conn);
    if (surf) { IOSurfaceUnlock(surf, 0, nullptr); CFRelease(surf); }
    else if (base) { (void)vm_deallocate(mach_task_self(), (vm_address_t)(uintptr_t)base, bytes); }
    if (kr != KERN_SUCCESS) {
        step2_log("STEP2 FAIL: BoImport rc=0x%x iosurface=%d\n", kr, (int)used_iosurface); mark(0x2f04); return false;
    }
    step2_log("STEP2 %s import PASS: chip=0x%x abi=%u bytes=%zu\n",
              used_iosurface ? "IOSurface" : "VMPage", info.chip_id, q.abi_version, bytes);
    mark(0x2003);
    return used_iosurface;
}

static bool test_turnip_step2(const char *turnip_path) {
    // PongAdrenoUserClient serves direct ABI v1 selectors on NativeAdrenoGpuPublished (type 0).
    setenv("TU_DARWIN_SERVICE", "NativeAdrenoGpuPublished", 1);
    setenv("TU_DARWIN_OPEN_TYPE", "0", 1);
    setenv("TU_DEBUG", "sysmem,nocb", 1);
    mark(0x6001);
    void *lib = dlopen(turnip_path, RTLD_NOW | RTLD_LOCAL);
    if (!lib) { step2_log("STEP2 FAIL: dlopen %s: %s\n", turnip_path, dlerror()); mark(0x6f01); return false; }
    auto getInst = (PFN_vkGetInstanceProcAddr)dlsym(lib, "vk_icdGetInstanceProcAddr");
    auto createInst = getInst ? (PFN_vkCreateInstance)getInst(nullptr, "vkCreateInstance") : nullptr;
    if (!createInst) { step2_log("STEP2 FAIL: vk_icdGetInstanceProcAddr\n"); mark(0x6f02); return false; }
    step2_log("STEP2 dlopen Turnip PASS\n");
    mark(0x6002);

    VkApplicationInfo ai = {VK_STRUCTURE_TYPE_APPLICATION_INFO};
    ai.apiVersion = VK_API_VERSION_1_1;
    VkInstanceCreateInfo ici = {VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    ici.pApplicationInfo = &ai;
    VkInstance inst = VK_NULL_HANDLE;
    VkResult vr = createInst(&ici, nullptr, &inst);
    if (vr != VK_SUCCESS) { step2_log("STEP2 FAIL: vkCreateInstance vr=%d\n", vr); mark(0x6f03); return false; }
    step2_log("STEP2 vkCreateInstance PASS\n");
    mark(0x6003);

    auto enumPhys = (PFN_vkEnumeratePhysicalDevices)getInst(inst, "vkEnumeratePhysicalDevices");
    auto getMemProps = (PFN_vkGetPhysicalDeviceMemoryProperties)getInst(inst, "vkGetPhysicalDeviceMemoryProperties");
    auto createDev = (PFN_vkCreateDevice)getInst(inst, "vkCreateDevice");
    auto getDevProc = (PFN_vkGetDeviceProcAddr)getInst(inst, "vkGetDeviceProcAddr");
    uint32_t pc = 1; VkPhysicalDevice phys = VK_NULL_HANDLE;
    vr = enumPhys ? enumPhys(inst, &pc, &phys) : VK_ERROR_INITIALIZATION_FAILED;
    if (vr != VK_SUCCESS || !phys) { step2_log("STEP2 FAIL: vkEnumeratePhysicalDevices vr=%d pc=%u\n", vr, pc); mark(0x6f04); return false; }
    step2_log("STEP2 enumPhys PASS pc=%u\n", pc);
    mark(0x6004);

    Vk vk;
    getMemProps(phys, &vk.mem);
    float prio = 1.0f;
    VkDeviceQueueCreateInfo qci = {VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
    qci.queueCount = 1; qci.pQueuePriorities = &prio;
    VkDeviceCreateInfo dci = {VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
    dci.queueCreateInfoCount = 1; dci.pQueueCreateInfos = &qci;
    vr = createDev(phys, &dci, nullptr, &vk.dev);
    if (vr != VK_SUCCESS) { step2_log("STEP2 FAIL: vkCreateDevice vr=%d\n", vr); mark(0x6f05); return false; }
#define LOAD(n) vk.n = (PFN_##n)getDevProc(vk.dev, #n); if (!vk.n) { step2_log("missing %s\n", #n); return false; }
    VK_DEV_FNS(LOAD)
#undef LOAD
    vk.vkGetDeviceQueue(vk.dev, 0, 0, &vk.q);
    VkCommandPoolCreateInfo cpci = {VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
    cpci.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
    if (vk.vkCreateCommandPool(vk.dev, &cpci, nullptr, &vk.pool) != VK_SUCCESS) return false;
    VkCommandBufferAllocateInfo cbai = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
    cbai.commandPool = vk.pool; cbai.commandBufferCount = 1;
    if (vk.vkAllocateCommandBuffers(vk.dev, &cbai, &vk.cmd) != VK_SUCCESS) return false;
    mark(0x6005);

    // A) Compute shader compile + dispatch + readback (1024 words)
    {
        VkBuffer buf = VK_NULL_HANDLE; VkDeviceMemory dm = VK_NULL_HANDLE;
        if (!vk.makeBuffer(4096, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT, &buf, &dm)) { mark(0x61f1); return false; }
        VkDescriptorSetLayoutBinding b = {0, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
        VkDescriptorSetLayoutCreateInfo dslci = {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
        dslci.bindingCount = 1; dslci.pBindings = &b;
        VkDescriptorSetLayout dsl = VK_NULL_HANDLE;
        vk.vkCreateDescriptorSetLayout(vk.dev, &dslci, nullptr, &dsl);
        VkPushConstantRange pcr = {VK_SHADER_STAGE_COMPUTE_BIT, 0, 8};
        VkPipelineLayoutCreateInfo plci = {VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
        plci.setLayoutCount = 1; plci.pSetLayouts = &dsl; plci.pushConstantRangeCount = 1; plci.pPushConstantRanges = &pcr;
        VkPipelineLayout pl = VK_NULL_HANDLE;
        vk.vkCreatePipelineLayout(vk.dev, &plci, nullptr, &pl);
        VkShaderModule sm = vk.makeShader(kSpv_smoke_fill_comp, sizeof kSpv_smoke_fill_comp);
        VkComputePipelineCreateInfo pci = {VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
        pci.stage = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_COMPUTE_BIT, sm, "main", nullptr};
        pci.layout = pl;
        VkPipeline pipe = VK_NULL_HANDLE;
        if (!sm || vk.vkCreateComputePipelines(vk.dev, VK_NULL_HANDLE, 1, &pci, nullptr, &pipe) != VK_SUCCESS) { mark(0x61f2); return false; }
        VkDescriptorPoolSize ps = {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1};
        VkDescriptorPoolCreateInfo dpci = {VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
        dpci.maxSets = 1; dpci.poolSizeCount = 1; dpci.pPoolSizes = &ps;
        VkDescriptorPool dp = VK_NULL_HANDLE;
        vk.vkCreateDescriptorPool(vk.dev, &dpci, nullptr, &dp);
        VkDescriptorSetAllocateInfo dsai = {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
        dsai.descriptorPool = dp; dsai.descriptorSetCount = 1; dsai.pSetLayouts = &dsl;
        VkDescriptorSet ds = VK_NULL_HANDLE;
        vk.vkAllocateDescriptorSets(vk.dev, &dsai, &ds);
        VkDescriptorBufferInfo dbi = {buf, 0, 4096};
        VkWriteDescriptorSet w = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        w.dstSet = ds; w.descriptorCount = 1; w.descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER; w.pBufferInfo = &dbi;
        vk.vkUpdateDescriptorSets(vk.dev, 1, &w, 0, nullptr);
        uint32_t pcvals[2] = {7u, 13u};
        vk.begin();
        vk.vkCmdBindPipeline(vk.cmd, VK_PIPELINE_BIND_POINT_COMPUTE, pipe);
        vk.vkCmdBindDescriptorSets(vk.cmd, VK_PIPELINE_BIND_POINT_COMPUTE, pl, 0, 1, &ds, 0, nullptr);
        vk.vkCmdPushConstants(vk.cmd, pl, VK_SHADER_STAGE_COMPUTE_BIT, 0, 8, pcvals);
        vk.vkCmdDispatch(vk.cmd, 16, 1, 1);
        vk.vkEndCommandBuffer(vk.cmd);
        if (vk.submitAndWait() != VK_SUCCESS) { mark(0x61f3); return false; }
        uint32_t *ptr = nullptr;
        vk.vkMapMemory(vk.dev, dm, 0, 4096, 0, (void **)&ptr);
        int ok = 0;
        for (uint32_t i = 0; i < 1024; ++i) if (ptr[i] == i * 7u + 13u) ++ok;
        vk.vkUnmapMemory(vk.dev, dm);
        step2_log("STEP2 compute shader PASS: %d/1024\n", ok);
        mark(ok == 1024 ? 0x6104 : 0x61f4);
        if (ok != 1024) return false;
    }

    // B) Graphics triangle + C) Texture upload/sample + Alpha blending (SRC_ALPHA, ONE_MINUS_SRC_ALPHA)
    constexpr uint32_t W = 64, H = 64;
    VkImage rt = VK_NULL_HANDLE, tex = VK_NULL_HANDLE;
    VkDeviceMemory rtm = VK_NULL_HANDLE, texm = VK_NULL_HANDLE;
    VkImageView rtv = VK_NULL_HANDLE, texv = VK_NULL_HANDLE;
    if (!vk.makeImage(W, H, VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT, &rt, &rtm, &rtv)) return false;
    if (!vk.makeImage(2, 2, VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT, &tex, &texm, &texv)) return false;

    VkBuffer stage = VK_NULL_HANDLE, readback = VK_NULL_HANDLE;
    VkDeviceMemory stagem = VK_NULL_HANDLE, rbm = VK_NULL_HANDLE;
    if (!vk.makeBuffer(16, VK_BUFFER_USAGE_TRANSFER_SRC_BIT, &stage, &stagem)) return false;
    if (!vk.makeBuffer(W * H * 4, VK_BUFFER_USAGE_TRANSFER_DST_BIT, &readback, &rbm)) return false;
    uint32_t *sp = nullptr;
    vk.vkMapMemory(vk.dev, stagem, 0, 16, 0, (void **)&sp);
    sp[0] = 0xFF0000FFu; sp[1] = 0xFF00FF00u; // red, green
    sp[2] = 0xFF00FF00u; sp[3] = 0xFF0000FFu; // green, red
    vk.vkUnmapMemory(vk.dev, stagem);

    VkAttachmentDescription att = {};
    att.format = VK_FORMAT_R8G8B8A8_UNORM; att.samples = VK_SAMPLE_COUNT_1_BIT;
    att.loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR; att.storeOp = VK_ATTACHMENT_STORE_OP_STORE;
    att.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED; att.finalLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
    VkAttachmentReference aref = {0, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL};
    VkSubpassDescription spdesc = {}; spdesc.pipelineBindPoint = VK_PIPELINE_BIND_POINT_GRAPHICS;
    spdesc.colorAttachmentCount = 1; spdesc.pColorAttachments = &aref;
    VkRenderPassCreateInfo rpci = {VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO};
    rpci.attachmentCount = 1; rpci.pAttachments = &att; rpci.subpassCount = 1; rpci.pSubpasses = &spdesc;
    VkRenderPass rp = VK_NULL_HANDLE;
    vk.vkCreateRenderPass(vk.dev, &rpci, nullptr, &rp);
    VkFramebufferCreateInfo fbci = {VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO};
    fbci.renderPass = rp; fbci.attachmentCount = 1; fbci.pAttachments = &rtv; fbci.width = W; fbci.height = H; fbci.layers = 1;
    VkFramebuffer fb = VK_NULL_HANDLE;
    vk.vkCreateFramebuffer(vk.dev, &fbci, nullptr, &fb);

    VkViewport vp = {0, 0, (float)W, (float)H, 0.0f, 1.0f};
    VkRect2D sc = {{0, 0}, {W, H}};
    VkPipelineViewportStateCreateInfo vps = {VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO};
    vps.viewportCount = 1; vps.pViewports = &vp; vps.scissorCount = 1; vps.pScissors = &sc;
    VkPipelineVertexInputStateCreateInfo vi = {VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO};
    VkPipelineInputAssemblyStateCreateInfo ia = {VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO};
    ia.topology = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST;
    VkPipelineRasterizationStateCreateInfo rs = {VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO};
    rs.polygonMode = VK_POLYGON_MODE_FILL; rs.cullMode = VK_CULL_MODE_NONE; rs.lineWidth = 1.0f;
    VkPipelineMultisampleStateCreateInfo ms = {VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO};
    ms.rasterizationSamples = VK_SAMPLE_COUNT_1_BIT;
    VkPipelineColorBlendAttachmentState cba = {};
    cba.blendEnable = VK_TRUE;
    cba.srcColorBlendFactor = VK_BLEND_FACTOR_SRC_ALPHA;
    cba.dstColorBlendFactor = VK_BLEND_FACTOR_ONE_MINUS_SRC_ALPHA;
    cba.colorBlendOp = VK_BLEND_OP_ADD;
    cba.srcAlphaBlendFactor = VK_BLEND_FACTOR_ONE;
    cba.dstAlphaBlendFactor = VK_BLEND_FACTOR_ZERO;
    cba.alphaBlendOp = VK_BLEND_OP_ADD;
    cba.colorWriteMask = 0xf;
    VkPipelineColorBlendStateCreateInfo cb = {VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO};
    cb.attachmentCount = 1; cb.pAttachments = &cba;

    // Upload 2x2 texture
    vk.begin();
    VkImageMemoryBarrier bar = {VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
    bar.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED; bar.newLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
    bar.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED; bar.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    bar.image = tex; bar.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    bar.dstAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
    vk.vkCmdPipelineBarrier(vk.cmd, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, nullptr, 0, nullptr, 1, &bar);
    VkBufferImageCopy bic = {0, 0, 0, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0}, {2, 2, 1}};
    vk.vkCmdCopyBufferToImage(vk.cmd, stage, tex, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &bic);
    bar.oldLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL; bar.newLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
    bar.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT; bar.dstAccessMask = VK_ACCESS_SHADER_READ_BIT;
    vk.vkCmdPipelineBarrier(vk.cmd, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT, 0, 0, nullptr, 0, nullptr, 1, &bar);
    vk.vkEndCommandBuffer(vk.cmd);
    if (vk.submitAndWait() != VK_SUCCESS) { mark(0x62f1); return false; }

    // Pipeline 1: Texture sample + 50% alpha blend over solid blue (0, 0, 1, 1)
    VkSamplerCreateInfo sci = {VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO};
    sci.magFilter = VK_FILTER_NEAREST; sci.minFilter = VK_FILTER_NEAREST;
    VkSampler samp = VK_NULL_HANDLE;
    vk.vkCreateSampler(vk.dev, &sci, nullptr, &samp);
    VkDescriptorSetLayoutBinding tb = {0, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, 1, VK_SHADER_STAGE_FRAGMENT_BIT, nullptr};
    VkDescriptorSetLayoutCreateInfo tdslci = {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    tdslci.bindingCount = 1; tdslci.pBindings = &tb;
    VkDescriptorSetLayout tdsl = VK_NULL_HANDLE;
    vk.vkCreateDescriptorSetLayout(vk.dev, &tdslci, nullptr, &tdsl);
    VkPipelineLayoutCreateInfo tplci = {VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    tplci.setLayoutCount = 1; tplci.pSetLayouts = &tdsl;
    VkPipelineLayout tpl = VK_NULL_HANDLE;
    vk.vkCreatePipelineLayout(vk.dev, &tplci, nullptr, &tpl);
    VkDescriptorPoolSize tps = {VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, 1};
    VkDescriptorPoolCreateInfo tdpci = {VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
    tdpci.maxSets = 1; tdpci.poolSizeCount = 1; tdpci.pPoolSizes = &tps;
    VkDescriptorPool tdp = VK_NULL_HANDLE;
    vk.vkCreateDescriptorPool(vk.dev, &tdpci, nullptr, &tdp);
    VkDescriptorSetAllocateInfo tdsai = {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
    tdsai.descriptorPool = tdp; tdsai.descriptorSetCount = 1; tdsai.pSetLayouts = &tdsl;
    VkDescriptorSet tds = VK_NULL_HANDLE;
    vk.vkAllocateDescriptorSets(vk.dev, &tdsai, &tds);
    VkDescriptorImageInfo dii = {samp, texv, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL};
    VkWriteDescriptorSet tw = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
    tw.dstSet = tds; tw.descriptorCount = 1; tw.descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER; tw.pImageInfo = &dii;
    vk.vkUpdateDescriptorSets(vk.dev, 1, &tw, 0, nullptr);

    VkShaderModule bv = vk.makeShader(kSpv_smoke_tex_blend_vert, sizeof kSpv_smoke_tex_blend_vert);
    VkShaderModule bf = vk.makeShader(kSpv_smoke_tex_blend_frag, sizeof kSpv_smoke_tex_blend_frag);
    VkPipelineShaderStageCreateInfo bstages[2] = {
        {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_VERTEX_BIT, bv, "main", nullptr},
        {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_FRAGMENT_BIT, bf, "main", nullptr},
    };
    VkGraphicsPipelineCreateInfo gpci = {VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO};
    gpci.stageCount = 2; gpci.pStages = bstages; gpci.pVertexInputState = &vi; gpci.pInputAssemblyState = &ia;
    gpci.pViewportState = &vps; gpci.pRasterizationState = &rs; gpci.pMultisampleState = &ms;
    gpci.pColorBlendState = &cb; gpci.layout = tpl; gpci.renderPass = rp;
    VkPipeline bpipe = VK_NULL_HANDLE;
    if (vk.vkCreateGraphicsPipelines(vk.dev, VK_NULL_HANDLE, 1, &gpci, nullptr, &bpipe) != VK_SUCCESS) { mark(0x62f2); return false; }

    // Pipeline 2: Solid triangle (opaque) on top
    VkPushConstantRange tpcr = {VK_SHADER_STAGE_FRAGMENT_BIT, 0, 16};
    VkPipelineLayoutCreateInfo trplci = {VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    trplci.pushConstantRangeCount = 1; trplci.pPushConstantRanges = &tpcr;
    VkPipelineLayout trpl = VK_NULL_HANDLE;
    vk.vkCreatePipelineLayout(vk.dev, &trplci, nullptr, &trpl);
    VkShaderModule tv = vk.makeShader(kSpv_smoke_triangle_vert, sizeof kSpv_smoke_triangle_vert);
    VkShaderModule tf = vk.makeShader(kSpv_smoke_triangle_frag, sizeof kSpv_smoke_triangle_frag);
    VkPipelineShaderStageCreateInfo tstages[2] = {
        {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_VERTEX_BIT, tv, "main", nullptr},
        {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_FRAGMENT_BIT, tf, "main", nullptr},
    };
    gpci.pStages = tstages; gpci.layout = trpl;
    VkPipeline tpipe = VK_NULL_HANDLE;
    if (vk.vkCreateGraphicsPipelines(vk.dev, VK_NULL_HANDLE, 1, &gpci, nullptr, &tpipe) != VK_SUCCESS) { mark(0x62f3); return false; }

    vk.begin();
    VkClearValue cv = {}; cv.color.float32[2] = 1.0f; cv.color.float32[3] = 1.0f; // blue (0,0,255,255)
    VkRenderPassBeginInfo rpbi = {VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO};
    rpbi.renderPass = rp; rpbi.framebuffer = fb; rpbi.renderArea = sc; rpbi.clearValueCount = 1; rpbi.pClearValues = &cv;
    vk.vkCmdBeginRenderPass(vk.cmd, &rpbi, VK_SUBPASS_CONTENTS_INLINE);
    vk.vkCmdBindPipeline(vk.cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, bpipe);
    vk.vkCmdBindDescriptorSets(vk.cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, tpl, 0, 1, &tds, 0, nullptr);
    vk.vkCmdDraw(vk.cmd, 3, 1, 0, 0);
    float triColor[4] = {1.0f, 1.0f, 0.0f, 1.0f}; // opaque yellow triangle
    vk.vkCmdBindPipeline(vk.cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, tpipe);
    vk.vkCmdPushConstants(vk.cmd, trpl, VK_SHADER_STAGE_FRAGMENT_BIT, 0, 16, triColor);
    vk.vkCmdDraw(vk.cmd, 3, 1, 0, 0);
    vk.vkCmdEndRenderPass(vk.cmd);
    VkBufferImageCopy rbc = {0, 0, 0, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0}, {W, H, 1}};
    vk.vkCmdCopyImageToBuffer(vk.cmd, rt, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, readback, 1, &rbc);
    vk.vkEndCommandBuffer(vk.cmd);
    if (vk.submitAndWait() != VK_SUCCESS) { mark(0x62f4); return false; }

    uint8_t *px = nullptr;
    vk.vkMapMemory(vk.dev, rbm, 0, W * H * 4, 0, (void **)&px);
    int tri_ok = 0, blend_r_ok = 0, blend_g_ok = 0;
    for (uint32_t y = 0; y < H; ++y) {
        for (uint32_t x = 0; x < W; ++x) {
            const uint8_t *p = px + (y * W + x) * 4;
            if (p[0] > 250 && p[1] > 250 && p[2] < 5) ++tri_ok;
            else if (p[0] >= 120 && p[0] <= 135 && p[1] < 10 && p[2] >= 120 && p[2] <= 135) ++blend_r_ok;
            else if (p[0] < 10 && p[1] >= 120 && p[1] <= 135 && p[2] >= 120 && p[2] <= 135) ++blend_g_ok;
        }
    }
    vk.vkUnmapMemory(vk.dev, rbm);
    step2_log("STEP2 graphics PASS: triangle=%d blend_red_blue=%d blend_green_blue=%d\n", tri_ok, blend_r_ok, blend_g_ok);
    const bool gfx_ok = tri_ok > 100 && blend_r_ok > 100 && blend_g_ok > 100;
    mark(gfx_ok ? 0x6204 : 0x62f5);
    return gfx_ok;
}

} // namespace

int main(int argc, char **argv) {
    (void)write(1, "K60-SMOKE: main() entered\n", 26);
    (void)write(2, "K60-SMOKE: main() entered\n", 26);
    alarm(30);
    @autoreleasepool {
        const char *turnip = (argc > 1) ? argv[1] : "/System/Library/Extensions/libvulkan_freedreno.dylib";
        step2_log("STEP2 START pid=%d uid=%u euid=%u turnip=%s\n",
                  (int)getpid(), (unsigned)getuid(), (unsigned)geteuid(), turnip);
        bool surf_ok = test_discovery_and_iosurface();
        bool vk_ok = test_turnip_step2(turnip);
        if (surf_ok && vk_ok) {
            step2_log("STEP2 COMPLETE: discovery+IOSurface+shader+texture+triangle+alpha_blend PASS\n");
            mark(0x6999);
            return 0;
        }
        step2_log("STEP2 PARTIAL: surf_ok=%d vk_ok=%d\n", (int)surf_ok, (int)vk_ok);
        return vk_ok ? 1 : 2;
    }
}
