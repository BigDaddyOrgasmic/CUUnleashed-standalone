#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define PROJECT_CU_DEV 1

#include "app_status.h"
#include "data_cmd.h"
#include "utils/dataframe.h"

static uint8_t tx_buffer[4096];
static data_frame_tx_t tx = {.buffer = tx_buffer};
static uint16_t delay_calls;
static uint16_t delay_total;

void nrf_delay_ms(uint32_t ms) { delay_calls++; delay_total += ms; }
void app_run_button_function(uint8_t index) { (void)index; }
uint32_t nrf_power_resetreas_get(void) { return 4; }

data_frame_tx_t *data_frame_make(uint16_t cmd, uint16_t status, uint16_t length, uint8_t *data) {
    tx_buffer[0] = 0x11;
    tx_buffer[2] = cmd >> 8; tx_buffer[3] = cmd;
    tx_buffer[4] = status >> 8; tx_buffer[5] = status;
    tx_buffer[6] = length >> 8; tx_buffer[7] = length;
    tx.length = 9 + length + 1;
    if (length) memcpy(tx_buffer + 9, data, length);
    tx_buffer[tx.length - 1] = 0;
    return &tx;
}
uint8_t data_frame_lrc(const uint8_t *data, size_t size) {
    uint8_t sum = 0;
    while (size--) sum += *data++;
    return (uint8_t)(0x100 - sum);
}

#include "../../firmware/application/src/dev/dev_cmd.c"

static void test_log_ring_wraps_and_clears(void) {
    dev_cmd_init();
    for (unsigned i = 0; i < 70; i++) dev_cmd_log(9, i);
    data_frame_tx_t *log = dev_cmd_handle(DATA_CMD_DEV_LOG, 0, 0, NULL);
    assert(log != NULL);
    uint16_t count = (uint16_t)(tx_buffer[9] << 8 | tx_buffer[10]);
    assert(count == 24);
    /* Entry stride is 8 bytes (uptime BE32, category, code, pad); code sits at +5. */
    uint8_t last = tx_buffer[9 + 2 + 23 * 8 + 5];
    assert(last == 69);
    dev_cmd_handle(DATA_CMD_DEV_LOG, 0, 0, NULL);
    log = dev_cmd_handle(DATA_CMD_DEV_LOG, 0, 0, NULL);
    assert((tx_buffer[9] << 8 | tx_buffer[10]) == 0);
    puts("dev log: ok");
}

static void test_fault_delay_and_drop(void) {
    dev_cmd_init();
    uint8_t body[8] = {0, 0, 0, 0, 0, 0, 0, 0};
    body[0] = 7;                 // delay 7 ms
    body[1] = 0x76;              // force BUSY
    body[2] = 3;                 // drop the next three replies (the fault reply itself is the first)
    body[3] = 0; body[4] = 0;    // every command
    assert(dev_cmd_handle(DATA_CMD_DEV_FAULT, 0, 8, body) != NULL);

    dev_cmd_fault_before(DATA_CMD_HF14A_SCAN);
    assert(delay_calls == 1 && delay_total == 7);

    data_frame_tx_t *reply = data_frame_make(DATA_CMD_HF14A_SCAN, STATUS_HF_TAG_OK, 0, NULL);
    assert(!dev_cmd_fault_mutate(reply));      // first reply is dropped

    reply = data_frame_make(DATA_CMD_HF14A_SCAN, STATUS_HF_TAG_OK, 0, NULL);
    assert(!dev_cmd_fault_mutate(reply));      // second reply is dropped

    reply = data_frame_make(DATA_CMD_HF14A_SCAN, STATUS_HF_TAG_OK, 0, NULL);
    assert(dev_cmd_fault_mutate(reply));       // status is patched in place
    assert(tx_buffer[5] == 0x76);
    assert(tx_buffer[tx.length - 1] == data_frame_lrc(tx_buffer + 9, tx.length - 10));
    puts("dev fault: ok");
}

static void test_sim_family(void) {
    dev_cmd_init();
    uint8_t family = DEV_SIM_NFCA;
    assert(dev_cmd_handle(DATA_CMD_DEV_SIM, 0, 1, &family) != NULL);
    uint16_t status = 0, length = 0;
    uint8_t out[16];
    assert(dev_cmd_sim(DATA_CMD_HF14A_SCAN, &status, out, sizeof(out), &length));
    assert(status == STATUS_HF_TAG_OK && length == 9 && out[0] == 4);

    family = DEV_SIM_EMPTY;
    dev_cmd_handle(DATA_CMD_DEV_SIM, 0, 1, &family);
    assert(dev_cmd_sim(DATA_CMD_EM410X_SCAN, &status, out, sizeof(out), &length));
    assert(status == STATUS_LF_TAG_NO_FOUND && length == 0);
    puts("dev sim: ok");
}

static void test_limit_echo_button_stats(void) {
    dev_cmd_init();
    assert(dev_cmd_ble_limit(4096) == 512);
    assert(dev_cmd_ble_limit(244) == 244);
    uint8_t limit[2] = {0, 5};
    assert(dev_cmd_handle(DATA_CMD_DEV_BLE_LIMIT, 0, 2, limit) != NULL);
    assert(dev_cmd_ble_limit(244) == 20);

    uint8_t payload[NFCA_COMMAND_OUTPUT_BYTES] = {1, 2, 3};
    data_frame_tx_t *echo = dev_cmd_handle(DATA_CMD_DEV_ECHO, 0, sizeof(payload), payload);
    assert(echo != NULL);
    assert(tx_buffer[9] == 1 && tx_buffer[10] == 2);

    uint8_t index = 3;
    assert(dev_cmd_handle(DATA_CMD_DEV_BUTTON, 0, 1, &index) != NULL);

    data_frame_tx_t *stats = dev_cmd_handle(DATA_CMD_DEV_STATS, 0, 0, NULL);
    assert(stats != NULL && tx.length == 9 + 32 + 1);
    assert(tx_buffer[9] == 0 && tx_buffer[12] == 4);   // reset reason
    /* 1510 exists in the map for Phase 7; until then it answers NOT_IMPLEMENTED. */
    data_frame_tx_t *mcp = dev_cmd_handle(DATA_CMD_DEV_MCP, 0, 0, NULL);
    assert(mcp != NULL && tx_buffer[5] == STATUS_NOT_IMPLEMENTED);
    puts("dev misc: ok");
}

int main(void) {
    test_log_ring_wraps_and_clears();
    test_fault_delay_and_drop();
    test_sim_family();
    test_limit_echo_button_stats();
    return 0;
}
