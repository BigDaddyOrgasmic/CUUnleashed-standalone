#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "app_status.h"
#include "dataframe.h"
#include "net/ble_api.h"
#include "services/control.h"

static api_source_t seen;
static api_source_t emitted_source;

api_response_t api_execute(api_source_t source, api_operation_t operation,
    uint32_t id, uint16_t argument, const uint8_t *body, size_t size,
    uint8_t *output, size_t capacity) {
    (void)operation; (void)id; (void)argument; (void)body; (void)size; (void)capacity;
    seen = source;
    output[0] = 0x5a;
    return (api_response_t){200, "application/octet-stream", 1};
}

size_t classic_job_read(uint32_t job, uint8_t *output, size_t capacity) {
    (void)job;
    if (capacity < 8) return 0;
    memset(output, 0x7e, 8);
    output[7] = 1;
    return 8;
}
void classic_job_reset(void) {}
uint16_t ble_nus_payload_limit(void) { return 244; }
void ble_link_profile(uint8_t a, uint8_t b, uint8_t *out) { (void)a; (void)b; memset(out, 0, 24); }
bool ble_stream_response(uint8_t *data, uint16_t length) { (void)data; (void)length; return true; }
void usb_cdc_request_end(void) {}

static uint8_t event_frame[64];
static data_frame_tx_t event_tx = {.buffer = event_frame};
data_frame_tx_t *data_frame_make(uint16_t cmd, uint16_t status, uint16_t length, uint8_t *data) {
    (void)status; (void)data;
    event_frame[2] = cmd >> 8; event_frame[3] = cmd;
    event_tx.length = length;
    return &event_tx;
}

#include "../../firmware/application/src/net/ble_api.c"

void app_cmd_emit(data_frame_tx_t *frame) { (void)frame; emitted_source = streamed_source; }

static uint16_t device(api_source_t source) {
    /* op DEVICE: HELLO is answered inside the envelope and never reaches the
     * service, so the source is only observable on a dispatched operation. */
    uint8_t request[12] = {1, 0, 0, 0, 1, BLE_API_DEVICE, 0, 0, 0, 0, 0, 0};
    uint8_t output[600];
    uint16_t length = 0;
    uint16_t status = ble_api_request(source, request, sizeof(request), output, sizeof(output), &length);
    assert(status == STATUS_SUCCESS);
    assert(length == BLE_API_RESPONSE_HEADER + 1);
    assert(output[8] == 0x5a);
    assert(output[5] == 0 && output[6] == 200);
    return status;
}

int main(void) {
    assert(device(API_SOURCE_USB) == STATUS_SUCCESS);
    assert(seen == API_SOURCE_USB);
    assert(device(API_SOURCE_BLE) == STATUS_SUCCESS);
    assert(seen == API_SOURCE_BLE);

    streamed_job = 9;
    streamed_source = API_SOURCE_USB;
    emitted_source = API_SOURCE_HTTP;
    ble_api_poll();
    assert(emitted_source == API_SOURCE_USB);
    assert(streamed_job == 0);
    puts("ble_api source: ok");
    return 0;
}
