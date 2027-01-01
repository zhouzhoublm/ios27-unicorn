// Minimal glue for the upstream source-storage runtime.
//
// SourceStorage.cpp and its 27 policy helpers expect the vendor diagnostic
// counters and a few optional UFS helpers. Our own driver exports the factory
// (native_ufs_source_create) and the real block devices; the symbols below are
// observation-only or bench-only and are deliberately inert here. Keeping them
// in one small translation unit avoids dragging the whole vendor driver in.
#include <stdint.h>
#include <stdbool.h>
#include <pexpert/pexpert.h>

extern "C" {
volatile uint64_t boot_log_errors = 0;
volatile uint64_t boot_log_rounds = 0;
volatile uint64_t boot_log_state = 0;
volatile uint64_t boot_log_open_refusal = 0;
void boot_log_tick(uint64_t) {}

int native_ufs_part_read(uint32_t, uint64_t, uint32_t, void *) { return -1; }
int native_ufs_part_find(const char *, uint32_t *, uint64_t *, uint64_t *) { return -1; }
int native_ufs_dme_get(uint32_t, uint32_t, uint32_t *) { return -1; }
void native_ufs_set_spin(uint32_t) {}
void native_ufs_set_zero_copy(int) {}

// AppleKeyStoreState (NativeKeyStoreEvents.cpp) runtime gates & counters.
volatile uint64_t native_aks_open_refused_count = 0;
volatile uint64_t native_aks_opened_count = 0;
volatile uint64_t native_aks_call_count = 0;
volatile uint32_t native_aks_last_selector = 0;
volatile int32_t native_aks_last_result = 0;

bool native_aks_state_enabled(void) {
  unsigned enabled = 0;
  return PE_parse_boot_argn("sheng-aks", &enabled, sizeof(enabled)) && enabled == 1;
}

uint32_t native_aks_lock_state(void) {
  uint32_t sls = 0;
  PE_parse_boot_argn("sheng-aks-sls", &sls, sizeof(sls));
  return sls;
}

void native_keyevents_open_refused(void) { native_aks_open_refused_count = native_aks_open_refused_count + 1; }
void native_aks_opened(void) { native_aks_opened_count = native_aks_opened_count + 1; }
void native_aks_call(uint32_t selector, int32_t result) {
  native_aks_call_count = native_aks_call_count + 1;
  native_aks_last_selector = selector;
  native_aks_last_result = result;
}

// Weak defaults for NativeRamBlock persistent UFS overlay hooks (volatile sparse RAM disk mode until wired).
__attribute__((weak, visibility("hidden"))) unsigned native_ufs_store_mode(void) { return 0; }
__attribute__((weak, visibility("hidden"))) int native_ufs_store_open(uint64_t, uint64_t *, const char **) { return 0; }
__attribute__((weak, visibility("hidden"))) int native_ufs_store_read(uint64_t, uint32_t, void *) { return 0; }
__attribute__((weak, visibility("hidden"))) int native_ufs_store_write(uint64_t, uint32_t, const void *) { return 0; }
__attribute__((weak, visibility("hidden"))) int native_ufs_store_sync(void) { return 0; }
__attribute__((weak, visibility("hidden"))) unsigned native_ufs_store_gpt_check(void) { return 0xff; }
}
