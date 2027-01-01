// SPDX-License-Identifier: BSD-2-Clause-Patent
/*
 * K60 AppleARMBacklight stub for iOS 27.
 *
 * CoreBrightness looks for a registry service carrying backlight-control and
 * answering IOObjectConformsTo("AppleARMBacklight").  On this board the 27
 * display path is GopFramebuffer + IOMobileFramebufferLegacy and nothing
 * publishes a backlight service: SpringBoard's BLS transitions never finish
 * and its watchdogs abort SpringBoard in a respring loop.
 *
 * This supplies the service identity and the display-parameter range, and
 * drives the panel's DSI DCS 0x51 online brightness (the same 12-bit DBV
 * transport validated by the iOS 16 brightness-19 build).  A request with
 * brightness-nits <= 0 sends the real DCS 0x28/0x10 panel sleep sequence; a
 * positive request wakes the panel (0x11/0x29) and then sends 0x51.  The
 * service is gated by boot-arg k60_backlight_stub=1; k60_backlight_dsi=0 keeps
 * the identity but leaves the panel untouched.
 */
#include <IOKit/IOService.h>
#include <IOKit/IOLib.h>
#include <IOKit/IOWorkLoop.h>
#include <IOKit/IOTimerEventSource.h>
#include <IOKit/IOPlatformExpert.h>
#include <libkern/c++/OSData.h>
#include <libkern/c++/OSDictionary.h>
#include <libkern/c++/OSNumber.h>
#include <libkern/c++/OSSymbol.h>
#include <libkern/libkern.h>
#include <pexpert/pexpert.h>

extern "C" void k60_applebacklight_stub_start(void);
extern "C" bool k60_dsi_init(void);
extern "C" int k60_dsi_set_dbv(uint32_t dbv);
extern "C" int k60_dsi_panel_on(void);
extern "C" int k60_dsi_panel_off(void);

namespace {

constexpr uint32_t kMaxLevel = 2047;
constexpr uint32_t kMaxNits = 500;
constexpr uint32_t kMinDbv = 0x4;
constexpr uint32_t kMaxDbv = 0xfff;

/* iPadOS 27 sends signed 16.16 nits and ramps them itself; the published
 * marketing table spans 2..500 nits.  This is the reference mapping. */
uint32_t levelForNits(int32_t fixed)
{
    if (fixed <= 0) {
        return 0;
    }
    const uint64_t scale = (uint64_t)kMaxNits << 16;
    const uint64_t scaled = ((uint64_t)(uint32_t)fixed * kMaxLevel + scale / 2) / scale;

    if (scaled < 1) {
        return 1;
    }
    return scaled > kMaxLevel ? kMaxLevel : (uint32_t)scaled;
}

/* 0 is off; every lit level maps into the panel's 0x4..0xfff 12-bit DBV
 * range, the same endpoints the iOS 16 brightness-19 build used. */
uint32_t dbvFromLevel(uint32_t level)
{
    if (level == 0) {
        return 0;
    }
    if (level > kMaxLevel) {
        level = kMaxLevel;
    }
    const uint32_t spanDbv = kMaxDbv - kMinDbv;
    const uint32_t spanLevel = kMaxLevel - 1;
    const uint32_t steps = ((level - 1) * spanDbv + spanLevel / 2) / spanLevel;

    return kMinDbv + steps;
}

uint32_t milliNitsFromLevel(uint32_t level)
{
    return (uint32_t)(((uint64_t)level * kMaxNits * 1000ull) / kMaxLevel);
}

} // namespace

class K60AppleBacklightStub final : public IOService
{
    OSDeclareDefaultStructors(K60AppleBacklightStub)

public:
    static void startStub(void);
    virtual IOReturn setProperties(OSObject *properties) APPLE_KEXT_OVERRIDE;
    virtual void stop(IOService *provider) APPLE_KEXT_OVERRIDE;
    virtual void free(void) APPLE_KEXT_OVERRIDE;

private:
    static const OSMetaClass *gAppleClass;
    static bool gImpersonating;
    static uint32_t gPublished;
    static volatile uint32_t gRequestLevel;
    static volatile uint32_t gRequestValid;
    uint32_t fRequests = 0;
    uint32_t fLevel = 2047;
    uint32_t fDsiFailures = 0;
    bool fDsiOk = false;
    bool fPanelAsleep = false;
    bool fStopped = false;
    IOWorkLoop *fLoop = nullptr;
    IOTimerEventSource *fTimer = nullptr;
    bool fTimerAdded = false;

    bool impersonate(void);
    void startWorker(void);
    void publishValue(uint32_t level);
    void publishProperties(void);
    static void requestAction(OSObject *owner, IOTimerEventSource *timer);
};

const OSMetaClass *K60AppleBacklightStub::gAppleClass = nullptr;
bool K60AppleBacklightStub::gImpersonating = false;
uint32_t K60AppleBacklightStub::gPublished = 0;
volatile uint32_t K60AppleBacklightStub::gRequestLevel = 0;
volatile uint32_t K60AppleBacklightStub::gRequestValid = 0;

/*
 * The 27 kernel already carries AppleARMPlatform's AppleARMBacklight class, so
 * the class name here must stay unique (a duplicate name panics at
 * registration).  After impersonate(), getMetaClass() answers the prelinked
 * AppleARMBacklight metaclass, which is what CoreBrightness's
 * IOObjectConformsTo and the sandbox walk.
 */
K60AppleBacklightStub::MetaClass K60AppleBacklightStub::gMetaClass;
const OSMetaClass * const K60AppleBacklightStub::metaClass =
    &K60AppleBacklightStub::gMetaClass;
const OSMetaClass * const K60AppleBacklightStub::superClass =
    &IOService::gMetaClass;

K60AppleBacklightStub::K60AppleBacklightStub(const OSMetaClass *meta)
    : IOService(meta)
{
}

K60AppleBacklightStub::~K60AppleBacklightStub()
{
}

const OSMetaClass *
K60AppleBacklightStub::getMetaClass() const
{
    if (__atomic_load_n(&gImpersonating, __ATOMIC_ACQUIRE) && gAppleClass != nullptr) {
        return gAppleClass;
    }
    return &gMetaClass;
}

OSMetaClassConstructorInit(K60AppleBacklightStub, IOService, )
OSDefineDefaultStructors(K60AppleBacklightStub, IOService)

bool
K60AppleBacklightStub::impersonate(void)
{
    if (gAppleClass == nullptr) {
        const OSSymbol *name = OSSymbol::withCString("AppleARMBacklight");

        if (name != nullptr) {
            gAppleClass = OSMetaClass::getMetaClassWithName(name);
            name->release();
        }
    }
    if (gAppleClass == nullptr) {
        return false;
    }
    __atomic_store_n(&gImpersonating, true, __ATOMIC_RELEASE);
    return true;
}

void
K60AppleBacklightStub::publishValue(uint32_t level)
{
    OSDictionary *brightness = OSDictionary::withCapacity(3);
    OSDictionary *milliNits = OSDictionary::withCapacity(3);
    OSDictionary *parameters = OSDictionary::withCapacity(2);

    if (brightness != nullptr) {
        OSNumber *min = OSNumber::withNumber(0ULL, 32);
        OSNumber *max = OSNumber::withNumber((uint64_t)kMaxLevel, 32);
        OSNumber *cur = OSNumber::withNumber((uint64_t)level, 32);

        if (min != nullptr && max != nullptr && cur != nullptr) {
            brightness->setObject("min", min);
            brightness->setObject("max", max);
            brightness->setObject("value", cur);
        }
        OSSafeReleaseNULL(min);
        OSSafeReleaseNULL(max);
        OSSafeReleaseNULL(cur);
    }
    if (milliNits != nullptr) {
        OSNumber *min = OSNumber::withNumber(2ULL * 1000, 32);
        OSNumber *max = OSNumber::withNumber((uint64_t)kMaxNits * 1000, 32);
        OSNumber *cur = OSNumber::withNumber(milliNitsFromLevel(level), 32);

        if (min != nullptr && max != nullptr && cur != nullptr) {
            milliNits->setObject("min", min);
            milliNits->setObject("max", max);
            milliNits->setObject("value", cur);
        }
        OSSafeReleaseNULL(min);
        OSSafeReleaseNULL(max);
        OSSafeReleaseNULL(cur);
    }
    if (parameters != nullptr) {
        if (brightness != nullptr) {
            parameters->setObject("brightness", brightness);
        }
        if (milliNits != nullptr) {
            parameters->setObject("BrightnessMilliNits", milliNits);
        }
        setProperty("IODisplayParameters", parameters);
    }
    OSSafeReleaseNULL(parameters);
    OSSafeReleaseNULL(milliNits);
    OSSafeReleaseNULL(brightness);
}

void
K60AppleBacklightStub::publishProperties(void)
{
    OSDictionary *brightness = OSDictionary::withCapacity(3);
    OSDictionary *milliNits = OSDictionary::withCapacity(3);
    OSDictionary *parameters = OSDictionary::withCapacity(2);

    if (brightness != nullptr) {
        static const struct {
            const char *key;
            uint32_t value;
        } levels[] = {
            { "min", 0 },
            { "max", 2047 },
            { "value", 2047 },
        };

        for (unsigned int i = 0; i < sizeof(levels) / sizeof(levels[0]); i++) {
            OSNumber *n = OSNumber::withNumber(levels[i].value, 32);

            if (n != nullptr) {
                brightness->setObject(levels[i].key, n);
                n->release();
            }
        }
    }
    if (milliNits != nullptr) {
        static const struct {
            const char *key;
            uint32_t value;
        } nits[] = {
            { "min", 2000 },
            { "max", 500000 },
            { "value", 500000 },
        };

        for (unsigned int i = 0; i < sizeof(nits) / sizeof(nits[0]); i++) {
            OSNumber *n = OSNumber::withNumber(nits[i].value, 32);

            if (n != nullptr) {
                milliNits->setObject(nits[i].key, n);
                n->release();
            }
        }
    }
    if (parameters != nullptr) {
        if (brightness != nullptr) {
            parameters->setObject("brightness", brightness);
        }
        if (milliNits != nullptr) {
            parameters->setObject("BrightnessMilliNits", milliNits);
        }
        setProperty("IODisplayParameters", parameters);
    }

    /*
     * iPadOS 27 CoreBrightness reads the marketing table, the product
     * luminances and the six-key calibration dictionary while it builds the
     * display container; missing values crash backboardd in CoreBrightness.
     * The numbers only scale the slider (the panel luminance was not
     * measured).  The panel itself remains under the GOP presenter.
     */
    {
        const int32_t marketing[3] = {
            (int32_t)(2U << 16), (int32_t)(140U << 16), (int32_t)(500U << 16),
        };

        if (OSData *data = OSData::withBytes(marketing, sizeof(marketing))) {
            setProperty("backlight-marketing-table", data);
            data->release();
        }
    }
    {
        const int32_t maxFixed = (int32_t)(500U << 16);

        if (OSData *data = OSData::withBytes(&maxFixed, sizeof(maxFixed))) {
            setProperty("LmaxProduct", data);
            data->release();
        }
    }
    {
        static const struct {
            const char *key;
            uint32_t nits;
        } products[] = {
            { "LminProduct", 2 },
            { "LmidProduct", 140 },
        };

        for (unsigned int i = 0; i < sizeof(products) / sizeof(products[0]); i++) {
            if (OSNumber *n = OSNumber::withNumber(products[i].nits, 32)) {
                setProperty(products[i].key, n);
                n->release();
            }
        }
    }
    {
        OSDictionary *cal = OSDictionary::withCapacity(6);

        if (cal != nullptr) {
            static const struct {
                const char *key;
                uint32_t nits;
            } fields[] = {
                { "lMinProduct", 2 },
                { "lMidProduct", 140 },
                { "lMaxProduct", 500 },
                { "lMinPanel", 2 },
                { "lMidPanel", 140 },
                { "lMaxPanel", 500 },
            };

            for (unsigned int i = 0; i < sizeof(fields) / sizeof(fields[0]); i++) {
                OSNumber *n = OSNumber::withNumber((uint64_t)fields[i].nits << 16, 32);

                if (n != nullptr) {
                    cal->setObject(fields[i].key, n);
                    n->release();
                }
            }
            setProperty("backlight-calibration-parameters", cal);
            cal->release();
        }
    }
    {
        const uint8_t force = 1;

        if (OSData *data = OSData::withBytes(&force, sizeof(force))) {
            setProperty("force-brightness-control", data);
            data->release();
        }
    }

    setProperty("backlight-control", kOSBooleanTrue);
    setProperty("NativeSandboxGrantProcess", "backboardd,WindowServer,corebrightnessd");

    OSSafeReleaseNULL(parameters);
    OSSafeReleaseNULL(milliNits);
    OSSafeReleaseNULL(brightness);
}

IOReturn
K60AppleBacklightStub::setProperties(OSObject *properties)
{
    OSDictionary *dict = OSDynamicCast(OSDictionary, properties);
    OSNumber *nits;
    OSNumber *brightness;
    OSNumber *fade;
    uint32_t goal;

    if (dict == nullptr) {
        return kIOReturnBadArgument;
    }
    nits = OSDynamicCast(OSNumber, dict->getObject("brightness-nits"));
    brightness = OSDynamicCast(OSNumber, dict->getObject("brightness"));
    fade = OSDynamicCast(OSNumber, dict->getObject("FadePeriod"));

    if (nits != nullptr) {
        /* iPadOS 27: signed 16.16 nits, ramped by the caller.  Zero or less is
         * the display going dark. */
        goal = levelForNits((int32_t)nits->unsigned32BitValue());
    } else if (brightness != nullptr) {
        const int32_t requested = (int32_t)brightness->unsigned32BitValue();

        goal = requested <= 0 ? 0u :
            ((uint32_t)requested > kMaxLevel ? kMaxLevel : (uint32_t)requested);
    } else {
        return kIOReturnSuccess;
    }

    if (fRequests < 24) {
        printf("K60-ARMBL: request #%u brightness=%u nits=0x%x fade=0x%x -> level=%u dbv=0x%x\n",
               (unsigned)(fRequests + 1),
               brightness != nullptr ? brightness->unsigned32BitValue() : 0U,
               nits != nullptr ? nits->unsigned32BitValue() : 0U,
               fade != nullptr ? fade->unsigned32BitValue() : 0U,
               goal, dbvFromLevel(goal));
    }
    fRequests++;
    fLevel = goal;
    __atomic_store_n(&gRequestLevel, goal, __ATOMIC_RELEASE);
    __atomic_store_n(&gRequestValid, 1u, __ATOMIC_RELEASE);
    if (fTimer != nullptr) {
        fTimer->setTimeoutUS(1);
    }
    publishValue(goal);
    return kIOReturnSuccess;
}

void
K60AppleBacklightStub::startWorker(void)
{
    uint32_t dsiAllowed = 1;

    fLoop = IOWorkLoop::workLoop();
    if (fLoop != nullptr) {
        fTimer = IOTimerEventSource::timerEventSource(this, requestAction);
        if (fTimer != nullptr &&
            fLoop->addEventSource(fTimer) == kIOReturnSuccess) {
            fTimerAdded = true;
        }
    }
    if (fTimer == nullptr) {
        printf("K60-ARMBL: no workloop timer; brightness requests stay logged only\n");
    }
    if (PE_parse_boot_argn("k60_backlight_dsi", &dsiAllowed, sizeof(dsiAllowed)) &&
        dsiAllowed == 0) {
        printf("K60-ARMBL: DSI output disabled by k60_backlight_dsi=0\n");
        return;
    }
    if (!k60_dsi_init()) {
        printf("K60-ARMBL: DSI unavailable; panel stays at its current brightness\n");
        return;
    }
    fDsiOk = true;
    const int onrc = k60_dsi_panel_on();
    const uint32_t dbv = dbvFromLevel(kMaxLevel);
    const int rc = k60_dsi_set_dbv(dbv);

    printf("K60-ARMBL: DSI ready; panel-on rc=%d; initial dbv=0x%x rc=%d\n",
           onrc, dbv, rc);
}

void
K60AppleBacklightStub::requestAction(OSObject *owner, IOTimerEventSource *sender)
{
    K60AppleBacklightStub *self = static_cast<K60AppleBacklightStub *>(owner);
    uint32_t level;
    uint32_t dbv;
    int rc = -1;

    (void)sender;
    if (self == nullptr || self->fStopped) {
        return;
    }
    if (!__atomic_exchange_n(&gRequestValid, 0u, __ATOMIC_ACQ_REL)) {
        return;
    }
    level = __atomic_load_n(&gRequestLevel, __ATOMIC_ACQUIRE);
    dbv = dbvFromLevel(level);
    if (self->fDsiOk) {
        if (level == 0) {
            if (!self->fPanelAsleep) {
                rc = k60_dsi_panel_off();
                if (rc == 0) {
                    self->fPanelAsleep = true;
                }
            } else {
                rc = 0;
            }
        } else {
            if (self->fPanelAsleep) {
                rc = k60_dsi_panel_on();
                if (rc == 0) {
                    self->fPanelAsleep = false;
                }
            } else {
                rc = 0;
            }
            if (!self->fPanelAsleep) {
                const int writeRc = k60_dsi_set_dbv(dbv);

                if (rc == 0) {
                    rc = writeRc;
                }
            }
        }
        if (rc != 0) {
            self->fDsiFailures++;
        }
    }
    self->fLevel = level;
    printf("K60-ARMBL: apply level=%u dbv=0x%x rc=%d asleep=%d dsi_failures=%u\n",
           level, dbv, rc, self->fPanelAsleep ? 1 : 0, self->fDsiFailures);
    self->publishValue(level);
}

void
K60AppleBacklightStub::stop(IOService *provider)
{
    fStopped = true;
    if (fTimer != nullptr) {
        fTimer->cancelTimeout();
        if (fLoop != nullptr && fTimerAdded) {
            fLoop->removeEventSource(fTimer);
            fTimerAdded = false;
        }
    }
    OSSafeReleaseNULL(fTimer);
    OSSafeReleaseNULL(fLoop);
    IOService::stop(provider);
}

void
K60AppleBacklightStub::free(void)
{
    OSSafeReleaseNULL(fTimer);
    OSSafeReleaseNULL(fLoop);
    IOService::free();
}

void
K60AppleBacklightStub::startStub(void)
{
    uint32_t enable = 0;
    K60AppleBacklightStub *svc;
    IOService *provider;

    if (!PE_parse_boot_argn("k60_backlight_stub", &enable, sizeof(enable)) || enable == 0) {
        return;
    }
    if (gPublished != 0) {
        return;
    }

    svc = OSTypeAlloc(K60AppleBacklightStub);
    if (svc == nullptr) {
        printf("K60-ARMBL: allocation failed\n");
        return;
    }
    if (!svc->init()) {
        printf("K60-ARMBL: init failed\n");
        svc->release();
        return;
    }
    if (!svc->impersonate()) {
        printf("K60-ARMBL: AppleARMBacklight metaclass not found\n");
        svc->release();
        return;
    }
    provider = IOService::getPlatform();
    if (provider == nullptr || !svc->attach(provider)) {
        printf("K60-ARMBL: attach failed provider=%p\n", provider);
        svc->release();
        return;
    }
    svc->startWorker();
    svc->publishProperties();
    svc->registerService();
    gPublished = 1;
    printf("K60-ARMBL: published class=AppleARMBacklight backlight-control=1 level=0..2047 nits=2..500 dsi=%d\n",
           svc->fDsiOk ? 1 : 0);
    svc->release();
}

extern "C" void
k60_applebacklight_stub_start(void)
{
    K60AppleBacklightStub::startStub();
}
