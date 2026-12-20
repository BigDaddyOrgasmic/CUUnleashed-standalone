#include "dev_cmd.h"
#include <string.h>

#include "app_status.h"
#include "data_cmd.h"
#include "net/ble_api.h"
#include "rfid/reader/hf/nfca_commands.h"

/* The SDK ships these as static inline; the host harness links real stubs
 * instead, so only fall back to a plain declaration when the headers are
 * not on the host include path. */
#if defined(__has_include)
#if __has_include("nrf_delay.h") && __has_include("nrf_power.h")
#include "nrf_delay.h"
#include "nrf_power.h"
#define DEV_SDK_INLINE 1
#endif
#endif
#ifndef DEV_SDK_INLINE
void nrf_delay_ms(uint32_t ms);
uint32_t nrf_power_resetreas_get(void);
#endif
void app_run_button_function(uint8_t index);

#ifdef PROJECT_CU_DEV

#define LOG_ENTRIES 24
typedef struct { uint32_t uptime; uint8_t category; uint8_t code; uint16_t pad; } log_entry_t;

static log_entry_t log_ring[LOG_ENTRIES];
/* The drain buffer is static: dev_cmd_handle only ever runs from the main
 * loop, and 386 bytes on the stack hurt more than in .bss here. */
static uint8_t log_out[2 + LOG_ENTRIES * 8];
static uint16_t log_head, log_count;
static uint16_t now_ms;

typedef struct {
    uint8_t delay_ms, status, drop;
    uint16_t target, expire_ms;
} fault_t;

static fault_t fault;
static uint32_t fault_set_at;
static uint8_t sim_family;
static uint16_t ble_limit;

void dev_cmd_log(uint8_t category, uint16_t code) {
    log_ring[log_head] = (log_entry_t){now_ms, category, (uint8_t)code, 0};
    log_head = (log_head + 1) % LOG_ENTRIES;
    if (log_count < LOG_ENTRIES) log_count++;
}

bool dev_cmd_active(void) { return true; }

void dev_cmd_tick(void) { now_ms++; }

void dev_cmd_fault_before(uint16_t cmd) {
    if (!fault.delay_ms || (fault.target && fault.target != cmd)) return;
    nrf_delay_ms(fault.delay_ms);
}

bool dev_cmd_fault_mutate(data_frame_tx_t *reply) {
    if (fault.target && fault.target != ((reply->buffer[2] << 8) | reply->buffer[3])) return true;
    if (fault.drop) { fault.drop--; return false; }
    if (fault.status) {
        reply->buffer[4] = 0;
        reply->buffer[5] = fault.status;
        reply->buffer[8] = data_frame_lrc(reply->buffer, 8);
        reply->buffer[reply->length - 1] = data_frame_lrc(reply->buffer + 9, reply->length - 10);
    }
    return true;
}

bool dev_cmd_expired(void) {
    return fault.expire_ms && now_ms - fault_set_at >= fault.expire_ms;
}

uint16_t dev_cmd_ble_limit(uint16_t limit) {
    uint16_t value = ble_limit ? ble_limit : limit;
    if (value < 20) value = 20;
    if (value > 512) value = 512;
    return value;
}

typedef struct { uint16_t cmd; uint8_t status, length; uint8_t body[16]; } sim_row_t;

static const sim_row_t sim_nfca[] = {
    {DATA_CMD_HF14A_SCAN, STATUS_HF_TAG_OK, 9,
     {4, 0xde, 0xad, 0xbe, 0xef, 0x04, 0x00, 0x08, 0x00}},
};
static const sim_row_t sim_nfcb[] = {
    {DATA_CMD_HF14B_SCAN, STATUS_HF_TAG_OK, 12,
     {0x50, 0x08, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7}},
};
static const sim_row_t sim_nfcv[] = {
    {DATA_CMD_HF15_INVENTORY, STATUS_HF_TAG_OK, 12,
     {0x00, 0x00, 0x07, 0xde, 0xad, 0xbe, 0xef, 0x04, 0x00, 0x00, 0x00, 0x01}},
};
static const sim_row_t sim_em410x[] = {
    {DATA_CMD_EM410X_SCAN, STATUS_LF_TAG_OK, 7, {0x00, 0x64, 1, 2, 3, 4, 5}},
};
static const sim_row_t sim_empty[] = {
    {DATA_CMD_HF14A_SCAN, STATUS_HF_TAG_NO, 0, {0}},
    {DATA_CMD_HF14B_SCAN, STATUS_HF_TAG_NO, 0, {0}},
    {DATA_CMD_HF15_INVENTORY, STATUS_HF_TAG_NO, 0, {0}},
    {DATA_CMD_EM410X_SCAN, STATUS_LF_TAG_NO_FOUND, 0, {0}},
};

static const sim_row_t *sim_lookup(uint16_t cmd) {
    const sim_row_t *table = NULL;
    size_t rows = 0;
    switch (sim_family) {
    case DEV_SIM_NFCA: table = sim_nfca; rows = 1; break;
    case DEV_SIM_NFCB: table = sim_nfcb; rows = 1; break;
    case DEV_SIM_NFCV: table = sim_nfcv; rows = 1; break;
    case DEV_SIM_EM410X: table = sim_em410x; rows = 1; break;
    case DEV_SIM_EMPTY: table = sim_empty; rows = 4; break;
    default: return NULL;
    }
    for (size_t i = 0; i < rows; i++) if (table[i].cmd == cmd) return &table[i];
    return NULL;
}

bool dev_cmd_sim(uint16_t cmd, uint16_t *status, uint8_t *output, size_t capacity, uint16_t *length) {
    const sim_row_t *row = sim_lookup(cmd);
    if (!row || row->length > capacity) return false;
    memcpy(output, row->body, row->length);
    *status = row->status;
    *length = row->length;
    return true;
}

data_frame_tx_t *dev_cmd_handle(uint16_t cmd, uint16_t status, uint16_t length, uint8_t *data) {
    (void)status; (void)length; (void)data;
    if (cmd == DATA_CMD_DEV_FAULT) {
        if (length != 8) return data_frame_make(cmd, STATUS_PAR_ERR, 0, NULL);
        fault.delay_ms = data[0]; fault.status = data[1]; fault.drop = data[2];
        fault.target = (uint16_t)(data[3] << 8 | data[4]);
        fault.expire_ms = (uint16_t)(data[5] << 8 | data[6]);
        fault_set_at = now_ms;
        dev_cmd_log(6, fault.status);
        if (fault.drop) fault.drop--;   // the fault reply itself consumes one
        return data_frame_make(cmd, STATUS_SUCCESS, 0, NULL);
    }
    if (cmd == DATA_CMD_DEV_SIM) {
        if (length != 1 || data[0] > DEV_SIM_EMPTY) return data_frame_make(cmd, STATUS_PAR_ERR, 0, NULL);
        sim_family = data[0];
        dev_cmd_log(7, sim_family);
        return data_frame_make(cmd, STATUS_SUCCESS, 0, NULL);
    }
    if (cmd == DATA_CMD_DEV_BLE_LIMIT) {
        if (length != 2) return data_frame_make(cmd, STATUS_PAR_ERR, 0, NULL);
        ble_limit = (uint16_t)(data[0] << 8 | data[1]);      // 0 restores auto
        dev_cmd_log(8, ble_limit);
        return data_frame_make(cmd, STATUS_SUCCESS, 0, NULL);
    }
    if (cmd == DATA_CMD_DEV_ECHO) {
        if (length > NFCA_COMMAND_OUTPUT_BYTES) return data_frame_make(cmd, STATUS_PAR_ERR, 0, NULL);
        return data_frame_make(cmd, STATUS_SUCCESS, length, data);
    }
    if (cmd == DATA_CMD_DEV_BUTTON) {
        if (length != 1 || data[0] > 6) return data_frame_make(cmd, STATUS_PAR_ERR, 0, NULL);
        app_run_button_function(data[0]);
        return data_frame_make(cmd, STATUS_SUCCESS, 0, NULL);
    }
    if (cmd == DATA_CMD_DEV_STATS) {
        uint8_t out[32] = {0};
        uint32_t reset = nrf_power_resetreas_get();
        for (unsigned i = 0; i < 4; i++) out[i] = reset >> (24 - 8 * i);
        for (unsigned i = 0; i < 4; i++) out[4 + i] = (now_ms / 1000) >> (24 - 8 * i);
        out[8] = fault.delay_ms; out[9] = fault.status; out[10] = fault.drop;
        out[11] = fault.target >> 8; out[12] = fault.target;
        out[13] = fault.expire_ms >> 8; out[14] = fault.expire_ms;
        out[15] = ble_limit >> 8; out[16] = ble_limit;
        out[17] = log_count >> 8; out[18] = log_count;
        out[19] = sim_family;
        return data_frame_make(cmd, STATUS_SUCCESS, sizeof(out), out);
    }
    if (cmd == DATA_CMD_DEV_MCP) return data_frame_make(cmd, STATUS_NOT_IMPLEMENTED, 0, NULL);
    if (cmd == DATA_CMD_DEV_LOG) {
        uint8_t *out = log_out;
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

void dev_cmd_init(void) {
    memset(log_ring, 0, sizeof(log_ring));
    log_head = log_count = now_ms = 0;
    memset(&fault, 0, sizeof(fault));
    fault_set_at = 0;
    sim_family = 0;
    ble_limit = 0;
}

#else
typedef int dev_cmd_unused;
#endif
