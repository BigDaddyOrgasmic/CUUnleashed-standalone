#include "dev_cmd.h"
#include <string.h>

#include "app_status.h"
#include "data_cmd.h"
#include "net/ble_api.h"
#include "rfid/reader/hf/nfca_commands.h"

/* Declared locally so the host test needs no nRF headers; the real symbols
 * come from the SDK at link time. */
void nrf_delay_ms(uint32_t ms);
uint32_t nrf_power_resetreas_get(void);
void app_run_button_function(uint8_t index);

#ifdef PROJECT_CU_DEV

#define LOG_ENTRIES 48
typedef struct { uint32_t uptime; uint8_t category; uint8_t code; uint16_t pad; } log_entry_t;

static log_entry_t log_ring[LOG_ENTRIES];
static uint16_t log_head, log_count;
static uint16_t now_ms;

void dev_cmd_init(void) {
    memset(log_ring, 0, sizeof(log_ring));
    log_head = log_count = now_ms = 0;
}

void dev_cmd_log(uint8_t category, uint16_t code) {
    log_ring[log_head] = (log_entry_t){now_ms, category, (uint8_t)code, 0};
    log_head = (log_head + 1) % LOG_ENTRIES;
    if (log_count < LOG_ENTRIES) log_count++;
}

bool dev_cmd_active(void) { return true; }

void dev_cmd_tick(void) { now_ms++; }

data_frame_tx_t *dev_cmd_handle(uint16_t cmd, uint16_t status, uint16_t length, uint8_t *data) {
    (void)status; (void)length; (void)data;
    if (cmd == DATA_CMD_DEV_LOG) {
        uint8_t out[2 + LOG_ENTRIES * 8];
        out[0] = log_count >> 8; out[1] = log_count;
        uint16_t start = (log_head + LOG_ENTRIES - log_count) % LOG_ENTRIES;
        for (uint16_t i = 0; i < log_count; i++) {
            log_entry_t *entry = &log_ring[(start + i) % LOG_ENTRIES];
            uint8_t *at = out + 2 + i * 8;
            at[0] = entry->uptime >> 24; at[1] = entry->uptime >> 16;
            at[2] = entry->uptime >> 8; at[3] = entry->uptime;
            at[4] = entry->category; at[5] = entry->code; at[6] = at[7] = 0;
        }
        uint16_t size = 2 + log_count * 8;
        log_count = 0;
        return data_frame_make(cmd, STATUS_SUCCESS, size, out);
    }
    return NULL;
}

void dev_cmd_fault_before(uint16_t cmd) { (void)cmd; }
bool dev_cmd_fault_mutate(data_frame_tx_t *reply) { (void)reply; return false; }
bool dev_cmd_expired(void) { return false; }
uint16_t dev_cmd_ble_limit(uint16_t limit) { return limit; }
bool dev_cmd_sim(uint16_t cmd, uint16_t *status, uint8_t *output, size_t capacity, uint16_t *length) {
    (void)cmd; (void)status; (void)output; (void)capacity; (void)length; return false;
}

#else
typedef int dev_cmd_unused;
#endif
