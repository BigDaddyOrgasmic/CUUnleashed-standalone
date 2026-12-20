#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "utils/dataframe.h"

#define DATA_CMD_DEV_FAULT     (1500)
#define DATA_CMD_DEV_LOG       (1501)
#define DATA_CMD_DEV_BLE_LIMIT (1502)
#define DATA_CMD_DEV_SIM       (1503)
#define DATA_CMD_DEV_STATS     (1504)
#define DATA_CMD_DEV_ECHO      (1505)
#define DATA_CMD_DEV_BUTTON    (1506)
#define DATA_CMD_DEV_MCP       (1510)

enum {
    DEV_SIM_OFF, DEV_SIM_NFCA, DEV_SIM_NFCB, DEV_SIM_NFCV,
    DEV_SIM_EM410X, DEV_SIM_EMPTY,
};

void dev_cmd_init(void);
void dev_cmd_tick(void);
data_frame_tx_t *dev_cmd_handle(uint16_t cmd, uint16_t status, uint16_t length, uint8_t *data);
bool dev_cmd_sim(uint16_t cmd, uint16_t *status, uint8_t *output, size_t capacity, uint16_t *length);
void dev_cmd_fault_before(uint16_t cmd);
bool dev_cmd_fault_mutate(data_frame_tx_t *reply);
bool dev_cmd_expired(void);
uint16_t dev_cmd_ble_limit(uint16_t limit);
void dev_cmd_log(uint8_t category, uint16_t code);
bool dev_cmd_active(void);
