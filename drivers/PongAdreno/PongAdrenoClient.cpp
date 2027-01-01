/* SPDX-License-Identifier: MIT */
/* NativeAdreno fixed-record ABI only. No AGX command ABI, mailbox,
 * fake Metal service or firmware-framebuffer export. */
#include "PongAdrenoCp.h"
#include "submit/AdrenoPM4.h"
#include <IOKit/IOService.h>
#include <IOKit/IOUserClient.h>
#include <IOKit/IOBufferMemoryDescriptor.h>
#include <IOKit/IOLib.h>
#include <pexpert/pexpert.h>
extern "C" vm_offset_t ml_io_map_unmappable(vm_offset_t phys_addr,vm_size_t size,uint32_t flags);
extern "C" void ml_io_unmap(vm_offset_t addr,vm_size_t sz);
extern "C" volatile uint32_t native_adreno_io_coherent;
namespace {
PongCpBackend *backend;
IOLock *client_gate;
bool slots[8];
struct Window {uint64_t start,bytes;};
/* 3.5 GiB (0x20000000..0x100000000) across 8 clients (NativeAdrenoMaxClients=8):
 * slot 0 (backboardd): 1024 MiB; slot 1: 512 MiB; slots 2..7: 320 MiB each. */
const Window windows[8]={
    {0x20000000,0x40000000},
    {0x60000000,0x20000000},
    {0x80000000,0x14000000},
    {0x94000000,0x14000000},
    {0xa8000000,0x14000000},
    {0xbc000000,0x14000000},
    {0xd0000000,0x14000000},
    {0xe4000000,0x14000000},
};
}
class PongAdrenoUserClient final:public IOUserClient {
    OSDeclareDefaultStructors(PongAdrenoUserClient)
    NativeAdrenoUserClient *core=nullptr;
    task_t owner=TASK_NULL;
    bool live=false,closing=false;
    unsigned slot=8;
    struct View {uint32_t token;IOMemoryDescriptor *memory;};
    View *views=nullptr;
    IORecursiveLock *operations=nullptr;
    static IOReturn action(OSObject *,void *,IOExternalMethodArguments *);
    IOReturn run(unsigned,const void *,size_t,void *,size_t);
    void dropViews(uint32_t token);
public:
    bool mount(task_t);
    IOReturn clientClose() APPLE_KEXT_OVERRIDE;
    void free() APPLE_KEXT_OVERRIDE;
    IOReturn clientMemoryForType(UInt32,IOOptionBits *,IOMemoryDescriptor **) APPLE_KEXT_OVERRIDE;
    IOReturn externalMethod(uint32_t,IOExternalMethodArguments *,IOExternalMethodDispatch *,OSObject *,void *) APPLE_KEXT_OVERRIDE;
};
OSDefineMetaClassAndStructors(PongAdrenoUserClient,IOUserClient)
class PongLogUserClient final:public IOUserClient {
    OSDeclareDefaultStructors(PongLogUserClient)
public:
    IOReturn clientClose() APPLE_KEXT_OVERRIDE { terminate(); return kIOReturnSuccess; }
    IOReturn externalMethod(uint32_t,IOExternalMethodArguments *args,IOExternalMethodDispatch *,OSObject *,void *) APPLE_KEXT_OVERRIDE {
        constexpr uint32_t kTunnelLogMagic = 0x4e544c47u; /* 'NTLG' */
        if (args && args->structureInput && args->structureInputSize >= 8 &&
            !args->scalarInputCount && !args->scalarOutputCount &&
            !args->structureInputDescriptor && !args->structureOutputDescriptor) {
            uint32_t magic = 0;
            memcpy(&magic, args->structureInput, sizeof(magic));
            if (magic == kTunnelLogMagic) {
                char msg[240];
                size_t n = args->structureInputSize - 4;
                if (n >= sizeof(msg)) n = sizeof(msg) - 1;
                memcpy(msg, static_cast<const uint8_t *>(args->structureInput) + 4, n);
                msg[n] = '\0';
                IOLog("K60-METAL27: %s\n", msg);
                return kIOReturnSuccess;
            }
        }
        return kIOReturnUnsupported;
    }
};
OSDefineMetaClassAndStructors(PongLogUserClient,IOUserClient)
class NativeAdrenoGpuPublished final:public IOService {
    OSDeclareDefaultStructors(NativeAdrenoGpuPublished)
public:
    IOReturn newUserClient(task_t,void *,UInt32,OSDictionary *,IOUserClient **) APPLE_KEXT_OVERRIDE;
};
OSDefineMetaClassAndStructors(NativeAdrenoGpuPublished,IOService)

bool PongAdrenoUserClient::mount(task_t task)
{
    owner=task;core=new NativeAdrenoUserClient;
    operations=IORecursiveLockAlloc();
    views=IONewZero(View,NativeAdrenoClientMaxObjects);
    if(!core || !views || !operations)return false;
    IOLockLock(client_gate);
    uint32_t abi_ver=NativeAdrenoAbiVersionLegacy;
    uint32_t abi_arg=0;
    if(PE_parse_boot_argn("pong_abi",&abi_arg,sizeof(abi_arg)) && abi_arg==2)
        abi_ver=NativeAdrenoAbiVersion;
    for(unsigned i=0;i<8;i++)if(!slots[i]){slot=i;break;}
    IOReturn result=slot<8?core->open(abi_ver,backend->vm,backend->submit,backend->ring,32,backend->output_bits):kIOReturnNoResources;
    if(!result)result=core->setScope(slot*NativeAdrenoAbiMaxQueues,windows[slot].start,windows[slot].bytes);
    if(!result)result=core->attachTimer(backend->timer);
    if(!result)result=core->attachStatus(backend->status);
    if(!result)result=core->attachDeviceInfo(&backend->info);
    if(!result){
        live=true;slots[slot]=true;backend->ring->requestContextReset();
        unsigned nlive=0;for(unsigned i=0;i<8;i++)if(slots[i])++nlive;
        static uint32_t g_slot_logs=0;
        if(__atomic_fetch_add(&g_slot_logs,1,__ATOMIC_RELAXED)<32)
            IOLog("K60-GPU-SLOT: open slot=%u live=%u/8 win=0x%llx+0x%llx\n",
                  slot,nlive,(unsigned long long)windows[slot].start,(unsigned long long)windows[slot].bytes);
    }
    else {
        if(slot>=8)IOLog("K60-GPU-SLOT: FULL (8/8)\n");
        if(core)core->releaseAll(&backend->clock,0);
    }
    IOLockUnlock(client_gate);return live;
}
void PongAdrenoUserClient::dropViews(uint32_t token)
{
    for(;;) {
        IOMemoryDescriptor *memory=nullptr;
        IOLockLock(client_gate);
        if(views)for(unsigned i=0;i<NativeAdrenoClientMaxObjects;i++)
            if(views[i].memory && (!token || views[i].token==token)) {memory=views[i].memory;views[i]={};break;}
        IOLockUnlock(client_gate);
        if(!memory)return;
        /* removeMappingForDescriptor hands back the task's map retained and leaves it mapped. Unmap it before the BO pages are freed:
         * a task killed on its memory ledger closes this client while its VM map is still intact, and freeing still-mapped pages
         * panics in pmap_assert_free (11-01 g216/g217, SBRendererService rendering Settings > Battery). */
        while(IOMemoryMap *map=removeMappingForDescriptor(memory)){map->unmap();map->release();}
        memory->release();
    }
}
IOReturn PongAdrenoUserClient::clientClose()
{
    if(operations)IORecursiveLockLock(operations);
    IOLockLock(client_gate);closing=true;IOLockUnlock(client_gate);
    dropViews(0);
    IOLockLock(client_gate);
    IOReturn result=live?core->releaseAll(&backend->clock,500000):kIOReturnSuccess;
    if(!result){if(live)slots[slot]=false;live=false;}
    /* Failed DMA retirement retains this core and its slot; never recycle it. */
    IOLockUnlock(client_gate);
    if(operations)IORecursiveLockUnlock(operations);
    if(!result)terminate();return result;
}
void PongAdrenoUserClient::free()
{
    if(views){dropViews(0);IODelete(views,View,NativeAdrenoClientMaxObjects);views=nullptr;}
    if(core && !live){delete core;core=nullptr;}
    if(operations){IORecursiveLockFree(operations);operations=nullptr;}
    IOUserClient::free();
}
IOReturn PongAdrenoUserClient::clientMemoryForType(UInt32 token,IOOptionBits *options,IOMemoryDescriptor **memory)
{
    if(!memory || !options)return kIOReturnBadArgument;*memory=nullptr;
    if(!operations)return kIOReturnNotReady;
    IORecursiveLockLock(operations);
    IOLockLock(client_gate);IOReturn result=kIOReturnNotReady;
    if(live && !closing) {
        for(unsigned i=0;i<NativeAdrenoClientMaxObjects;i++)if(views[i].memory && views[i].token==token) {
            *memory=views[i].memory;(*memory)->retain();result=kIOReturnSuccess;break;
        }
        if(!*memory) {
            NativeAdrenoMemory *bo=core->memoryForToken(token);
            size_t count=bo?bo->spanCount():0;
            if(count && count<=65536) {
                auto ranges=IONewData(IOAddressRange,count);
                if(ranges) {
                    for(size_t i=0;i<count;i++)ranges[i]={bo->spans()[i].physical,bo->spans()[i].bytes};
                    IOMemoryDescriptor *view=IOMemoryDescriptor::withAddressRanges(ranges,UInt32(count),
                        IOOptionBits(kIODirectionInOut)|IOOptionBits(kIOMemoryTypePhysical64),nullptr);
                    IODeleteData(ranges,IOAddressRange,count);
                    if(view) {
                        for(unsigned i=0;i<NativeAdrenoClientMaxObjects;i++)if(!views[i].memory) {
                            views[i]={token,view};view->retain();*memory=view;result=kIOReturnSuccess;break;
                        }
                        if(!*memory)view->release();
                    }
                }
            }
        }
    }
    *options=kIOMapAnywhere|kIOMapInhibitCache;IOLockUnlock(client_gate);
    IORecursiveLockUnlock(operations);return result;
}
IOReturn PongAdrenoUserClient::run(unsigned method,const void *in,size_t inBytes,void *out,size_t outBytes)
{
    if(current_task()!=owner)return kIOReturnNotPermitted;
    if(method==NativeAdrenoMethodBoCpuUnmap && inBytes==sizeof(NativeAdrenoAbiBoCpuUnmap)) {
        const auto *request=static_cast<const NativeAdrenoAbiBoCpuUnmap *>(in);
        IOLockLock(client_gate);bool last=live && core->mappingLeases(request->token)<=1;IOLockUnlock(client_gate);
        if(last)dropViews(request->token);
    }
    IOLockLock(client_gate);IOReturn result=kIOReturnNotReady;
    if(live && !closing && backend->healthy()) {
        /* Each page-table update runs with ALL ring jobs genuinely retired. */
        result=kIOReturnSuccess;
        if(method==NativeAdrenoMethodBoMap || method==NativeAdrenoMethodBoFree)
            result=backend->submit->waitAll(&backend->clock,500000);
        if(!result && method==NativeAdrenoMethodBoImport) {
            NativeAdrenoAbiBoImport request{};NativeAdrenoAbiBoAllocReply reply{};
            memcpy(&request,in,sizeof(request));result=core->importBo(&request,owner,&reply);
            if(!result)memcpy(out,&reply,sizeof(reply));
        } else if(!result) {
            /* A caller cannot monopolize the client_gate with an unbounded fence wait. */
            NativeAdrenoAbiWaitFence wait{};
            if(method==NativeAdrenoMethodWaitFence) {
                memcpy(&wait,in,sizeof(wait));if(wait.timeout_ns>500000000)wait.timeout_ns=500000000;
                in=&wait;
            }
            result=core->dispatch(method,in,inBytes,out,outBytes,&backend->clock);
            if(result!=kIOReturnSuccess && result!=kIOReturnTimeout) {
                static uint32_t g_err_logs = 0;
                if(__atomic_fetch_add(&g_err_logs,1,__ATOMIC_RELAXED)<16)
                    IOLog("K60-GPU-ERR: method=%u in=%zu out=%zu rc=0x%x\n",
                          (unsigned)method,inBytes,outBytes,(unsigned)result);
            }
        }
    }
    IOLockUnlock(client_gate);return result;
}
IOReturn PongAdrenoUserClient::action(OSObject *target,void *,IOExternalMethodArguments *args)
{
    auto *client=OSDynamicCast(PongAdrenoUserClient,target);
    if(!client || !args)return kIOReturnBadArgument;
    return client->run(args->selector,args->structureInput,args->structureInputSize,args->structureOutput,args->structureOutputSize);
}
IOReturn PongAdrenoUserClient::externalMethod(uint32_t selector,IOExternalMethodArguments *args,IOExternalMethodDispatch *,OSObject *,void *)
{
    /* 'NTNL' tunnel used by Turnip (tu_knl_darwin.cc) when opened through IOAcceleratorES (type 0x4147). */
    constexpr uint32_t kTunnelMagic = 0x4e544e4cu;
    constexpr uint32_t kTunnelLogMagic = 0x4e544c47u; /* 'NTLG' */
    if (args && args->structureInput && args->structureInputSize >= 8 &&
        !args->scalarInputCount && !args->scalarOutputCount &&
        !args->structureInputDescriptor && !args->structureOutputDescriptor) {
        uint32_t hdr[2] = {};
        memcpy(hdr, args->structureInput, sizeof(hdr));
        if (hdr[0] == kTunnelLogMagic) {
            char msg[240];
            size_t n = args->structureInputSize - 4;
            if (n >= sizeof(msg)) n = sizeof(msg) - 1;
            memcpy(msg, static_cast<const uint8_t *>(args->structureInput) + 4, n);
            msg[n] = '\0';
            IOLog("K60-METAL27: %s\n", msg);
            return kIOReturnSuccess;
        }
        if (hdr[0] == kTunnelMagic) {
            if (hdr[1] == 0xffffffffu) return kIOReturnSuccess;
            const uint32_t method = hdr[1];
            const size_t outNeed = NativeAdrenoUserClient::outputSize(method);
            const size_t inHave = args->structureInputSize - sizeof(hdr);
            if (outNeed == SIZE_MAX || !NativeAdrenoUserClient::validInputSize(method, inHave)) {
                if (method == NativeAdrenoMethodSubmitManifest || method == NativeAdrenoMethodSubmitManifestFlex)
                    return kIOReturnUnsupported;
                return (outNeed == SIZE_MAX) ? kIOReturnUnsupported : kIOReturnBadArgument;
            }
            if (args->structureOutputSize != outNeed)
                return kIOReturnBadArgument;
            if (!operations) return kIOReturnNotReady;
            const void *inPtr = inHave ? (static_cast<const uint8_t *>(args->structureInput) + sizeof(hdr)) : nullptr;
            void *outPtr = outNeed ? args->structureOutput : nullptr;
            IORecursiveLockLock(operations);
            auto result = run(method, inPtr, inHave, outPtr, outNeed);
            IORecursiveLockUnlock(operations);
            return result;
        }
    }
    size_t input=NativeAdrenoUserClient::inputSize(selector),output=NativeAdrenoUserClient::outputSize(selector);
    if(input==SIZE_MAX || output==SIZE_MAX)return kIOReturnUnsupported;
    if(selector==NativeAdrenoMethodSubmit && args &&
       args->structureInputSize==sizeof(NativeAdrenoAbiSubmitLegacy))
        input=sizeof(NativeAdrenoAbiSubmitLegacy);
    if(!operations)return kIOReturnNotReady;
    IOExternalMethodDispatch dispatch={action,0,uint32_t(input),0,uint32_t(output)};
    IORecursiveLockLock(operations);
    auto result=IOUserClient::externalMethod(selector,args,&dispatch,this,nullptr);
    IORecursiveLockUnlock(operations);return result;
}
IOReturn NativeAdrenoGpuPublished::newUserClient(task_t task,void *security,UInt32 type,OSDictionary *properties,IOUserClient **handler)
{
    if(!handler || (type!=0 && type!=0x4147))return kIOReturnUnsupported;*handler=nullptr;
    if(!backend || !backend->healthy())return kIOReturnNotReady;
    auto *client=new PongAdrenoUserClient;
    if(!client)return kIOReturnNoMemory;
    if(!client->initWithTask(task,security,type,properties) || !client->attach(this) || !client->start(this) || !client->mount(task)) {
        client->detach(this);client->release();return kIOReturnNoResources;
    }
    *handler=client;return kIOReturnSuccess;
}
#if defined(K60_GPU_CLIENT_STAGE)
extern "C" int k60_iogpu_family_loaded(void);
extern "C" IOService *native_adreno_accelerator_allocate(void);
extern "C" unsigned native_adreno_accelerator_instance_size(void);
static volatile uint32_t g_prop_reads = 0;
static volatile uint32_t g_accel_opens = 0;
static volatile int g_accel_ready = 0;
extern "C" int k60_gpu_accel_ready(void) { return __atomic_load_n(&g_accel_ready, __ATOMIC_ACQUIRE); }
extern "C" void native_adreno_note_property_read(const char *key)
{
    const uint32_t n = __atomic_fetch_add(&g_prop_reads, 1, __ATOMIC_RELAXED) + 1;
    if (key && (n <= 8 || !strcmp(key, "MetalPluginName"))) {
        IOLog("K60-GPU: IOAcceleratorES prop[%u]=%s\n", n, key);
    }
}
extern "C" IOReturn native_adreno_new_user_client(IOService *owner, task_t task, void *security,
    UInt32 type, OSDictionary *properties, IOUserClient **handler, unsigned limit)
{
    if (!handler) return kIOReturnBadArgument;
    *handler = nullptr;
    if (!backend || !backend->healthy()) return kIOReturnNotReady;
    if (type == 0x4148u) {
        auto *lc = new PongLogUserClient;
        if (!lc) return kIOReturnNoMemory;
        if (!lc->initWithTask(task, security, type, properties) || !lc->attach(owner) || !lc->start(owner)) {
            lc->detach(owner);
            lc->release();
            return kIOReturnNoResources;
        }
        static volatile uint32_t g_log_opens = 0;
        uint32_t ln = __atomic_fetch_add(&g_log_opens, 1, __ATOMIC_RELAXED) + 1;
        if (ln <= 16) IOLog("K60-LOGCLIENT: open #%u ok\n", ln);
        *handler = lc;
        return kIOReturnSuccess;
    }
    if (type != 0 && type != 0x4147 && (type & 0xffff0000u) != 0x41470000u)
        return kIOReturnUnsupported;
    if ((type & 0xffff0000u) == 0x41470000u) {
        IOLog("K60-GPU: marker type=0x%x\n", (unsigned)type);
        return kIOReturnUnsupported;
    }
    const uint32_t opens = __atomic_fetch_add(&g_accel_opens, 1, __ATOMIC_RELAXED) + 1;
    if (limit && opens > limit) return kIOReturnNoResources;
    auto *client = new PongAdrenoUserClient;
    if (!client) return kIOReturnNoMemory;
    if (!client->initWithTask(task, security, type, properties) || !client->attach(owner) ||
        !client->start(owner) || !client->mount(task)) {
        client->detach(owner);
        client->release();
        return kIOReturnNoResources;
    }
    *handler = client;
    return kIOReturnSuccess;
}
#endif
namespace {
/* Ported from PongAdrenoNativeGlue.cpp: prove both CPU->GPU dirty-line reads and
 * GPU->CPU clean-line writes against DRAM before setting native_adreno_io_coherent.
 * Eliminates ~4.5 ms/submit publishMapped() + acquireImported() maintenance on 58 MiB
 * of imported IOSurfaces when hardware snooping works.
 * pong_gpu_coherent: 2 probe (default), 1 force on, 0 off. */
bool dramPage(uint64_t pa,uint32_t *out)
{
    const vm_offset_t page=ml_io_map_unmappable(vm_offset_t(pa),0x1000,0x7 /* VM_WIMG_IO */);
    if(!page)return false;
    for(unsigned i=0;i<1024;++i)out[i]=reinterpret_cast<const volatile uint32_t *>(page)[i];
    ml_io_unmap(page,0x1000);
    return true;
}
bool cpFence(PongCpBackend *device,const uint32_t *words,size_t count)
{
    uint32_t fence=0,seen=0;
    if(device->ring->submit(words,count,&fence))return false;
    return device->ring->wait(fence,&device->clock,200000,&seen)==NativeAdrenoRingFenceComplete;
}
bool gpuCopyPage(PongCpBackend *device,uint64_t src,uint64_t dst)
{
    uint32_t words[8]={};
    if(AdrenoPM4Type7(0x75,5,&words[0])!=AdrenoPM4Success || AdrenoPM4Type7(0x12,0,&words[6])!=AdrenoPM4Success)return false;
    words[1]=1024;words[2]=uint32_t(src);words[3]=uint32_t(src>>32);words[4]=uint32_t(dst);words[5]=uint32_t(dst>>32);
    return cpFence(device,words,7);
}
bool coherenceProbe(PongCpBackend *device,char *row,size_t cap)
{
    constexpr size_t kBytes=4*4096;
    uint32_t k[8]={};unsigned attempts=0;
    uint8_t *buf=static_cast<uint8_t *>(IOMallocAligned(kBytes,4096));
    NativeAdrenoMemory mem;uint64_t handle=0,iova=0;
    IOReturn st=buf?mem.importTask(kernel_task,uint64_t(uintptr_t(buf)),kBytes,device->output_bits,kBytes):kIOReturnNoMemory;
    k[0]=1;
    if(!st)st=device->vm->findAddress(0,kBytes,4096,&iova);
    if(!st){k[0]=2;st=device->vm->map(&mem,0,iova,3,1,3,&handle);}
    uint64_t phys[4]={};
    for(size_t j=0;!st && j<mem.spanCount();++j)
        for(size_t at=0;at<mem.spans()[j].bytes;at+=4096)phys[(mem.spans()[j].offset+at)/4096]=mem.spans()[j].physical+at;
    static uint32_t words[1024];
    bool pass=false;
    if(!st && phys[0] && phys[1] && phys[2] && phys[3]) {
        k[0]=3;
        volatile uint32_t *S=reinterpret_cast<volatile uint32_t *>(buf),*D=S+1024,*R=S+2048,*T=S+3072;
        bool dirty=false;
        for(unsigned attempt=0;attempt<8 && !st && !dirty;++attempt) {
            attempts=attempt+1;
            for(unsigned i=0;i<1024;++i){S[i]=0x11110000u|i;D[i]=0;R[i]=0x33330000u|i;T[i]=0x44440000u|i;}
            st=NativeAdrenoMaintainOwnedPages(buf,kBytes,NativeAdrenoCleanInvalidate);
            for(unsigned i=0;i<1024;++i)S[i]=0x22220000u|i;
            __asm__ volatile("dsb sy":::"memory");
            k[1]=0;
            if(!st && dramPage(phys[0],words))for(unsigned i=0;i<1024;i+=16)k[1]+=words[i]==(0x11110000u|i);
            dirty=k[1]>=48;
        }
        if(!st && dirty) {
            k[0]=4;
            if(gpuCopyPage(device,iova,iova+4096) && dramPage(phys[1],words)) {
                k[0]=5;
                for(unsigned i=0;i<1024;++i){k[2]+=words[i]==(0x22220000u|i);k[3]+=words[i]==(0x11110000u|i);}
            }
        }
        if(!st && k[0]==5)st=NativeAdrenoMaintainOwnedPages(const_cast<uint32_t *>(T),4096,NativeAdrenoClean);
        uint32_t touch=0;
        for(unsigned i=0;i<1024;++i)touch+=T[i];
        __asm__ volatile("dsb sy":::"memory");
        if(!st && k[0]==5 && gpuCopyPage(device,iova+8192,iova+12288)) {
            k[0]=6;
            for(unsigned i=0;i<1024;++i)k[4]+=T[i]==(0x33330000u|i);
            if(dramPage(phys[3],words))for(unsigned i=0;i<1024;++i)k[5]+=words[i]==(0x33330000u|i);
        }
        (void)touch;
        pass=k[0]==6 && k[1]>=48 && k[2]==1024 && k[4]==1024 && k[5]==1024;
    }
    k[6]=uint32_t(st);
    if(handle)(void)device->vm->unmap(handle);
    if(buf)(void)NativeAdrenoMaintainOwnedPages(buf,kBytes,NativeAdrenoCleanInvalidate);
    (void)mem.release();
    if(buf)IOFreeAligned(buf,kBytes);
    snprintf(row,cap,"d%u/64 a%u r%u/%u w%u/%u s%x k%u",k[1],attempts,k[2],k[3],k[4],k[5],k[6],k[0]);
    return pass;
}
}
bool PongAdrenoPublishClient(PongCpBackend *device)
{
    if(backend || !device || !device->healthy())return false;
    client_gate=IOLockAlloc();if(!client_gate)return false;backend=device;
    unsigned coherent=2;
    (void)PE_parse_boot_argn("pong_gpu_coherent",&coherent,sizeof(coherent));
    char row[96]="not probed";
    if(coherent==2)native_adreno_io_coherent=coherenceProbe(device,row,sizeof(row))?1:0;
    else native_adreno_io_coherent=coherent==1;
    IOLog("PONG ADRENO: IO coherence %s (pong_gpu_coherent=%u, probe %s)\n",
        native_adreno_io_coherent?"on":"off",coherent,row);
    auto *service=new NativeAdrenoGpuPublished;
    if(!service || !service->init() || !service->attach(IOService::getServiceRoot()))return false;
    service->setName("PongAdreno730");
    service->setProperty("PongAdrenoCPReady",true);
    service->setProperty("PongChipID",device->info.chip_id,32);
    service->setProperty("PongNativePageBytes",4096,32);
    /* The service exists only after real CP fences. This opt-in exposes the
     * native ABI to the render server, not an AGX or IOAcceleratorES ABI.
     * The plugin separately checks the guest/runtime before registration. */
    unsigned metal=0;
    bool enabled=PE_parse_boot_argn("pong_metal",&metal,sizeof(metal)) && metal==1;
    service->setProperty("PongMetal20G81Enabled",enabled);
    if(enabled)service->setProperty("NativeSandboxGrantProcess","backboardd,SpringBoard,Preferences,iconservicesagent,K60FpsBench,PosterBoard,chronod,MobileSafari,ClockPosterExtension,CollectionsPoster,MercuryPosterExtension,PhotosPosterProvider,InfographPoster,AmbientPhotoFramePosterProvider,WidgetRenderer_Default,Weather,WeatherPoster,GradientPosterExtension,Spotlight,mediaplaybackd");
    service->registerService();
#if defined(K60_GPU_CLIENT_STAGE)
    if (k60_iogpu_family_loaded()) {
        IOService *accel = native_adreno_accelerator_allocate();
        if (accel && accel->init() && accel->attach(IOService::getServiceRoot())) {
            accel->setName("AGXAccelerator");
            accel->setProperty("MetalPluginName", "NativeAdrenoMetal");
            accel->setProperty("PongAdrenoCPReady", true);
            accel->setProperty("PongChipID", device->info.chip_id, 32);
            accel->setProperty("PongNativePageBytes", 4096, 32);
            uint32_t abi_ver = NativeAdrenoAbiVersionLegacy, abi_arg = 0;
            if (PE_parse_boot_argn("pong_abi", &abi_arg, sizeof(abi_arg)) && abi_arg == 2)
                abi_ver = NativeAdrenoAbiVersion;
            accel->setProperty("PongNativeAbiVersion", abi_ver, 32);
            accel->setProperty("NativeSandboxGrantProcess", "backboardd,SpringBoard,Preferences,iconservicesagent,K60FpsBench,PosterBoard,chronod,MobileSafari,ClockPosterExtension,CollectionsPoster,MercuryPosterExtension,PhotosPosterProvider,InfographPoster,AmbientPhotoFramePosterProvider,WidgetRenderer_Default,Weather,WeatherPoster,GradientPosterExtension,Spotlight,mediaplaybackd");
            accel->registerService();
            __atomic_store_n(&g_accel_ready, 1, __ATOMIC_RELEASE);
            IOLog("K60-GPU: IOAcceleratorES/AGXAccelerator published size=%u MetalPluginName=NativeAdrenoMetal\n",
                  native_adreno_accelerator_instance_size());
        } else {
            IOLog("K60-GPU: IOAcceleratorES/AGXAccelerator init/attach failed\n");
        }
    } else {
        IOLog("K60-GPU: IOGPUFamily not loaded; skipping IOAcceleratorES publish\n");
    }
#endif
    return true;
}
