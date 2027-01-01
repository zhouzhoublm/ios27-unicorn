// SPDX-License-Identifier: BSD-2-Clause-Patent
// K60 (mondrian) iOS 27 touch probe. The HID device registration and digitizer
// usage-pair guard follow UniXNU/ShengHidInput's HidInputProbe.cpp
// (https://github.com/UniXNU/ShengHidInput, BSD-2-Clause-Patent), adapted for
// the K60 goodix source and the runtime-resolved IOHIDDevice metaclass.
#include <IOKit/IOService.h>
#include <IOKit/IOLib.h>
#include <libkern/c++/OSMetaClass.h>
#include <libkern/c++/OSSymbol.h>
#include <libkern/c++/OSIterator.h>
#include <libkern/c++/OSNumber.h>
#include <libkern/c++/OSDictionary.h>
#include <libkern/c++/OSKext.h>
#include <kern/thread.h>
#include <pexpert/pexpert.h>
#include <mach/kmod.h>
#include <stdint.h>

extern kmod_info_t g_kernel_kmod_info;
extern "C" kern_return_t OSKextLoadKextWithIdentifier(const char *identifier);
extern "C" IOService *native_hid_touch_allocate(void);
extern "C" IOService *native_hid_power_key_allocate(void);
extern "C" void k60_hid_bind_super_class(const OSMetaClass *meta);
extern "C" void k60_touch_goodix_start(void);
extern "C" void k60_buttons_start(void);
extern "C" uintptr_t const k60_input_init_start[] __asm__("section$start$__DATA$__k60_input_init");
extern "C" uintptr_t const k60_input_init_end[] __asm__("section$end$__DATA$__k60_input_init");

extern "C" {
static volatile uint32_t k60_touch_probe_stage;
static volatile uint32_t k60_touch_hid_events[8];
static volatile int k60_touch_hid_results[8];
static volatile uint32_t k60_touch_guard_logs;

void native_hid_input_observed(unsigned event, int result)
{
	if (event < 8) {
		k60_touch_hid_events[event] = k60_touch_hid_events[event] + 1;
		k60_touch_hid_results[event] = result;
	}
}

bool native_hid_input_requested(void)
{
	return false;
}

/* native_buttons_set_sink() is now provided by K60Buttons.c. */

static IORegistryEntry *findEventDriver(IORegistryEntry *parent, unsigned depth)
{
	if (!depth) return nullptr;
	OSIterator *it = parent->getChildIterator(gIOServicePlane);
	if (!it) return nullptr;
	IORegistryEntry *found = nullptr;
	while (OSObject *child = it->getNextObject()) {
		IORegistryEntry *entry = OSDynamicCast(IORegistryEntry, child);
		if (!entry) continue;
		if (entry->metaCast("IOHIDEventDriver")) { found = entry; break; }
		if ((found = findEventDriver(entry, depth - 1))) break;
	}
	it->release();
	return found;
}

static bool hasDigitizerPair(IORegistryEntry *driver)
{
	OSObject *pageValue = driver->copyProperty("PrimaryUsagePage");
	OSObject *usageValue = driver->copyProperty("PrimaryUsage");
	OSNumber *page = OSDynamicCast(OSNumber, pageValue);
	OSNumber *usage = OSDynamicCast(OSNumber, usageValue);
	bool paired = page && usage && page->unsigned32BitValue() == 0x0d && usage->unsigned32BitValue() == 4;
	OSSafeReleaseNULL(usageValue);
	OSSafeReleaseNULL(pageValue);
	return paired;
}

static void publishDigitizer(IORegistryEntry *driver)
{
	driver->setProperty("Built-In", kOSBooleanTrue);
	driver->setProperty("DisplayIntegrated", kOSBooleanTrue);
	/* backboardd drops a digitizer event unless the sending service has
	 * PrimaryUsagePage 0x0D and PrimaryUsage 4; the pair must go on the event
	 * service after it matched (setting it on the device changes matching). */
	driver->setProperty("PrimaryUsagePage", (unsigned long long)0x0d, 32);
	driver->setProperty("PrimaryUsage", (unsigned long long)4, 32);
	if (IORegistryEntry *interface = driver->getParentEntry(gIOServicePlane)) {
		interface->setProperty("Built-In", kOSBooleanTrue);
		interface->setProperty("DisplayIntegrated", kOSBooleanTrue);
		interface->setProperty("PrimaryUsagePage", (unsigned long long)0x0d, 32);
		interface->setProperty("PrimaryUsage", (unsigned long long)4, 32);
	}
}

static void digitizerPairGuard(void *context, wait_result_t result)
{
	(void)result;
	IORegistryEntry *device = static_cast<IORegistryEntry *>(context);
	unsigned stopAt = 180000;
	for (unsigned ms = 0; ms < stopAt; ms += 2) {
		if (IORegistryEntry *driver = findEventDriver(device, 4)) {
			if (device->getProperty("Built-In") && !hasDigitizerPair(driver)) {
				publishDigitizer(driver);
				if (k60_touch_guard_logs++ < 4)
					IOLog("K60-TOUCH: digitizer usage pair published at +%u ms\n", ms);
			}
			IOService *service = OSDynamicCast(IOService, driver);
			if (stopAt == 180000 && service && (service->getState() & kIOServiceRegisteredState) && ms + 10000 < stopAt)
				stopAt = ms + 10000;
		}
		IOSleep(2);
	}
	thread_terminate(current_thread());
}

void native_hid_live_checkpoint(IOService *device)
{
	IORegistryEntry *driver = findEventDriver(device, 4);
	if (!driver) return;
	if (device->getProperty("Built-In") && !hasDigitizerPair(driver))
		publishDigitizer(driver);
}

void k60_touch_probe_start(void)
{
	unsigned enabled = 0;
	if (!PE_parse_boot_argn("k60_touch", &enabled, sizeof(enabled)) || enabled != 1) return;
	if (__atomic_exchange_n(&k60_touch_probe_stage, 1, __ATOMIC_ACQ_REL)) return;

	printf("K60-TOUCH: probe start\n");
	kern_return_t hid_rc = OSKextLoadKextWithIdentifier("com.apple.iokit.IOHIDFamily");
	int event_rc = 0;
	if (hid_rc == KERN_SUCCESS)
		event_rc = OSKext::loadKextWithIdentifier("com.apple.iokit.IOHIDEventDriver", true, false,
			kOSKextExcludeNone, kOSKextExcludeNone, nullptr);
	printf("K60-TOUCH: load IOHIDFamily=0x%x IOHIDEventDriver=0x%x\n",
		(unsigned)hid_rc, (unsigned)event_rc);

	const OSSymbol *name = OSSymbol::withCString("IOHIDDevice");
	const OSMetaClass *supermeta = name ? OSMetaClass::getMetaClassWithName(name) : nullptr;
	unsigned super_size = supermeta ? supermeta->getClassSize() : 0;
	printf("K60-TOUCH: IOHIDDevice meta=%p size=%u\n", supermeta, super_size);
	if (name) name->release();
	if (!supermeta) return;

	k60_hid_bind_super_class(supermeta);
	void *handle = OSMetaClass::preModLoad(g_kernel_kmod_info.name);
	if (!handle) {
		printf("K60-TOUCH: OSMetaClass::preModLoad failed\n");
		return;
	}
	for (const uintptr_t *p = k60_input_init_start; p < k60_input_init_end; ++p) {
		void *raw = ptrauth_strip((void *)(*p), ptrauth_key_asia);
		if (raw) {
			void (*ctor)(void) = (void (*)(void))ptrauth_sign_unauthenticated(raw, ptrauth_key_asia, 0);
			ctor();
		}
	}
	IOReturn post_rc = OSMetaClass::postModLoad(handle);
	printf("K60-TOUCH: postModLoad rc=0x%x\n", (unsigned)post_rc);
	if (post_rc != kIOReturnSuccess) return;

	OSDictionary *match = IOService::serviceMatching("IOHIDResource");
	IOService *resource = match ? IOService::waitForMatchingService(match, 5000000000ULL) : nullptr;
	printf("K60-TOUCH: IOHIDResource=%p\n", resource);
	if (!resource) return;

	IOService *device = native_hid_touch_allocate();
	bool inited = device && device->metaCast("IOHIDDevice") && device->init();
	bool attached = inited && device->attach(resource);
	bool started = attached && device->start(resource);
	printf("K60-TOUCH: device=%p init=%d attach=%d start=%d\n",
		device, (int)inited, (int)attached, (int)started);
	if (!started) return;

	thread_t thread = THREAD_NULL;
	if (kernel_thread_start(digitizerPairGuard, device, &thread) == KERN_SUCCESS && thread != THREAD_NULL)
		thread_deallocate(thread);
	k60_touch_goodix_start();

	IOService *btnDevice = native_hid_power_key_allocate();
	bool btnInited = btnDevice && btnDevice->metaCast("IOHIDDevice") && btnDevice->init();
	bool btnAttached = btnInited && btnDevice->attach(resource);
	bool btnStarted = btnAttached && btnDevice->start(resource);
	printf("K60-KEYS: hid device=%p init=%d attach=%d start=%d\n",
		btnDevice, (int)btnInited, (int)btnAttached, (int)btnStarted);
	if (btnStarted)
		k60_buttons_start();
}

} // extern "C"
