#include "control.h"
#include "update_api.h"
#include "device_api.h"
#include "slot_api.h"
#include "desfire_reader.h"
#include "lf_commands.h"
#include "app_timer.h"
#include "app_status.h"
#include "data_cmd.h"
#include "rfid_main.h"
#include "nfca_commands.h"
#include "hf_reader.h"
#include "hf_radio.h"
#include "hf_sniff.h"
#include "web_tearoff.h"
#include "usb_main.h"
#include "mf1_darkside.h"
#include "nfca_session.h"
#include "nrf_power.h"
#include "nrf_pwr_mgmt.h"
#include <stdio.h>
#include <string.h>
#include <stdatomic.h>
#include "ble_main.h"
#include "classic_batch.h"
#include "classic_job.h"
#ifdef PROJECT_CU_DEV
#include "dev/dev_cmd.h"
#endif

static uint32_t session, next_session, renewed;
static device_mode_t previous_mode;
static bool reader_session;
static bool end_after_tearoff;
static api_source_t session_source;
static atomic_uchar disconnected_sources;
extern volatile bool m_is_field_on;

void web_session_end(void) {
    if (!session) return;
    if (web_tearoff_active()) {
        web_tearoff_cancel();
        end_after_tearoff = true;
        return;
    }
#ifdef PROJECT_CU_DEV
    dev_cmd_log(2, 0);
#endif
    classic_job_reset();
    nfca_session_close();
    mf1_darkside_reset();
    if (reader_session && previous_mode != DEVICE_MODE_READER) tag_mode_enter();
    web_slots_reset();
    session = 0;
    end_after_tearoff = false;
}

void web_session_disconnect(api_source_t source) {
    if (api_source_supported(source))
        atomic_fetch_or(&disconnected_sources, 1u << source);
}

bool api_source_supported(api_source_t source) {
    return source == API_SOURCE_HTTP || source == API_SOURCE_BLE || source == API_SOURCE_USB;
}

void web_session_poll(void) {
#ifdef PROJECT_CU_DEV
    dev_cmd_tick();
#endif
    unsigned disconnected = atomic_exchange(&disconnected_sources, 0);
    if (session && (disconnected & (1u << session_source))) web_session_end();
    if (end_after_tearoff && !web_tearoff_active()) web_session_end();
#ifdef PROJECT_CU_DEV
    if (session && dev_cmd_expired()) {
        dev_cmd_log(3, 0);
        web_session_end();
    }
#endif
    if (session && app_timer_cnt_diff_compute(app_timer_cnt_get(), renewed) >= APP_TIMER_TICKS(30000)) {
        web_session_end();
    }
}

bool web_session_active(void) {
    web_session_poll();
    if (web_update_entering()) return true;
    return session != 0;
}

static api_response_t result(unsigned status, size_t size) {
    return (api_response_t){status, "application/octet-stream", size};
}

api_response_t api_execute(api_source_t source, api_operation_t operation,
    uint32_t id, uint16_t argument, const uint8_t *body, size_t size,
    uint8_t *output, size_t capacity) {
    if (!api_source_supported(source)) return result(400, 0);
    bool read_only = operation <= API_UNKNOWN_READ;
    web_session_poll();
    if (session && session_source != source && !read_only) {
#ifdef PROJECT_CU_DEV
        dev_cmd_log(4, (uint8_t)operation);
#endif
        return result(409, 0);
    }
    bool sniff_call = argument == DATA_CMD_HF14A_SNIFF_LIVE || argument == DATA_CMD_HF15_SNIFF_LIVE;
    if ((web_update_entering() || ble_slave_rf_only()) && !read_only) return result(409, 0);
    /* A sniff job keeps the field while its own start/read/stop calls arrive. */
    if (!read_only && !sniff_call && (usb_cdc_tearoff_running() || hf_sniff_active()))
        return result(409, 0);
    switch (operation) {
    case API_DEVICE: case API_SLOT: case API_SETTINGS:
        return web_device_request(operation, argument, body, size, output, capacity);
    case API_UPDATE_INFO:
        return web_update_info(output, capacity);
    case API_STATUS: {
        int n = snprintf((char *)output, capacity,
            "{\"device\":\"Chameleon Ultra\",\"git\":\"%s\",\"busy\":%s}",
            GIT_VERSION, session || usb_cdc_tearoff_running() || hf_sniff_active() ? "true" : "false");
        if (n < 0 || (size_t)n >= capacity) return result(500, 0);
        return (api_response_t){200, "application/json", (size_t)n};
    }
    case API_READER_SESSION: case API_SLOT_SESSION: {
        if (size) return result(400, 0);
        if (capacity < 32) return result(500, 0);
        if (session || m_is_field_on || g_is_tag_emulating || nfca_session_active()) return result(409, 0);
        if (next_session == UINT32_MAX) return result(503, 0);
        previous_mode = get_device_mode();
        reader_session = operation == API_READER_SESSION;
        session = ++next_session;
        session_source = source;
        renewed = app_timer_cnt_get();
        web_slots_reset();
        if (reader_session && previous_mode != DEVICE_MODE_READER) reader_mode_enter();
#ifdef PROJECT_CU_DEV
        dev_cmd_log(1, (uint8_t)operation);
#endif
        int n = snprintf((char *)output, capacity, "{\"session\":%lu}", (unsigned long)session);
        return (api_response_t){200, "application/json", (size_t)n};
    }
    case API_END: case API_KEEPALIVE:
        if (size || !id || id != session) return result(409, 0);
        if (operation == API_END) web_session_end();
        else renewed = app_timer_cnt_get();
        return result(200, 0);
    case API_CLASSIC_JOB_START: case API_CLASSIC_JOB_CANCEL: case API_CLASSIC_JOB_READ: {
        if (!id || id != session || !reader_session || web_tearoff_active()) return result(409, 0);
        renewed = app_timer_cnt_get();
        if (operation == API_CLASSIC_JOB_START) {
            uint32_t job;
            if (capacity < 4) return result(500, 0);
            if (!classic_job_start(body, size, &job)) return result(409, 0);
            for (unsigned i = 0; i < 4; i++) output[i] = job >> (24 - 8 * i);
            return result(200, 4);
        }
        if (size != 4) return result(400, 0);
        uint32_t job = (uint32_t)body[0] << 24 | (uint32_t)body[1] << 16 | (uint32_t)body[2] << 8 | body[3];
        if (operation == API_CLASSIC_JOB_CANCEL) return result(classic_job_cancel(job) ? 200 : 409, 0);
        return result(200, classic_job_read(job, output, capacity));
    }
    case API_TEAROFF_START: case API_TEAROFF_STATE: case API_TEAROFF_CANCEL:
        if (!id || id != session || !reader_session) return result(409, 0);
        renewed = app_timer_cnt_get();
        if (operation == API_TEAROFF_START) {
            if (m_is_field_on || nfca_session_active() || web_tearoff_active() || classic_job_active())
                return result(409, 0);
            return result(web_tearoff_start(body, size) ? 200 : 400, 0);
        }
        if (size) return result(400, 0);
        if (operation == API_TEAROFF_CANCEL) { web_tearoff_cancel(); return result(200, 0); }
        if (capacity < WEB_TEAROFF_STATE_BYTES) return result(500, 0);
        return result(200, web_tearoff_state(output));
    case API_SLOT_OPEN: case API_SLOT_READ: case API_SLOT_BEGIN: case API_SLOT_WRITE:
    case API_SLOT_COMMIT: case API_SLOT_ACTIVATE: case API_SLOT_NICK: case API_SLOT_ENABLE: case API_SLOT_CLEAR: {
        if (!id || id != session || reader_session) return result(409, 0);
        if (size > 1024) return result(413, 0);
        if (m_is_field_on || g_is_tag_emulating) return result(409, 0);
        renewed = app_timer_cnt_get();
        api_response_t response = web_slots_request(operation, body, size, output, capacity);
        renewed = app_timer_cnt_get();
        return response;
    }
    case API_COMMAND: break;
    default: return result(404, 0);
    }
    if (!id || id != session || !reader_session) return result(409, 0);
    if (web_tearoff_active() || classic_job_active()) return result(409, 0);
    if (size > 1024 || capacity < NFCA_COMMAND_OUTPUT_BYTES + 2) return result(413, 0);
    uint16_t command = argument;
    switch (command) {
    case DATA_CMD_DESFIRE_READER:
    case DATA_CMD_HF15_INVENTORY:
    case DATA_CMD_HF15_GET_SYSTEM_INFO:
    case DATA_CMD_HF15_READ_BLOCK:
    case DATA_CMD_HF14B_SCAN:
    case DATA_CMD_ST25TB_INFO:
    case DATA_CMD_ST25TB_READ_BLOCK:
    case DATA_CMD_ST25TB_DUMP:
    case DATA_CMD_ST25TB_WRITE_BLOCK:
    case DATA_CMD_HF15_DUMP:
    case DATA_CMD_SLIX_PRIVACY_SCAN:
    case DATA_CMD_HF15_SECURITY:
    case DATA_CMD_MF1_DARKSIDE_STEP:
    case DATA_CMD_TYPE2_READ:
    case DATA_CMD_HF14A_SCAN:
    case DATA_CMD_MF1_DETECT_PRNG:
    case DATA_CMD_MF1_CHECK_KEYS_ON_BLOCK:
    case DATA_CMD_MF1_BATCH:
    case DATA_CMD_MF1_READ_ONE_BLOCK:
    case DATA_CMD_NFCA_WRITE_USER_UNIT:
    case DATA_CMD_TYPE2_AUTH_READ:
    case DATA_CMD_MF1_MAGIC_PROBE:
    case DATA_CMD_MF1_UID_SET:
    case DATA_CMD_MF1_TRAILER_SET:
    case DATA_CMD_MF1_INSPECT:
    case DATA_CMD_MF1_MAINTENANCE:
    case DATA_CMD_MF1_BLOCK0_SET:
    case DATA_CMD_MF1_READ_SECTOR:
    case DATA_CMD_MF1_COLLECT_OBSERVATIONS:
    case DATA_CMD_MF1_CAPTURE_SESSION:
    case DATA_CMD_ENTER_BOOTLOADER:
    case DATA_CMD_EM410X_SCAN:
    case DATA_CMD_LF_T55XX:
    case DATA_CMD_HIDPROX_SCAN:
    case DATA_CMD_IOPROX_SCAN:
    case DATA_CMD_PAC_SCAN:
    case DATA_CMD_VIKING_SCAN:
    case DATA_CMD_JABLOTRON_SCAN:
    case DATA_CMD_HF14A_SNIFF_LIVE:
    case DATA_CMD_HF15_SNIFF_LIVE: break;
#ifdef PROJECT_CU_DEV
    case DATA_CMD_DEV_FAULT:
    case DATA_CMD_DEV_LOG:
    case DATA_CMD_DEV_BLE_LIMIT:
    case DATA_CMD_DEV_SIM:
    case DATA_CMD_DEV_STATS:
    case DATA_CMD_DEV_ECHO:
    case DATA_CMD_DEV_BUTTON: break;
    case DATA_CMD_DEV_MCP: break;
#endif
    default: return result(404, 0);
    }
#ifdef PROJECT_CU_DEV
    /* Dev commands answer through their own dispatcher, then their frame is
     * copied back as status plus body like every other API command. */
    if (command >= DATA_CMD_DEV_FAULT && command <= DATA_CMD_DEV_MCP) {
        data_frame_tx_t *reply = dev_cmd_handle(command, STATUS_SUCCESS, size, (uint8_t *)body);
        if (reply == NULL) return result(404, 0);
        uint16_t dev_status = (uint16_t)(reply->buffer[4] << 8 | reply->buffer[5]);
        size_t dev_length = (size_t)(reply->buffer[6] << 8 | reply->buffer[7]);
        if (dev_length > capacity - 2) dev_length = capacity - 2;
        memcpy(output + 2, reply->buffer + 9, dev_length);
        output[0] = dev_status >> 8; output[1] = dev_status;
        renewed = app_timer_cnt_get();
        return result(200, dev_length + 2);
    }
    uint16_t sim_status, sim_length = 0;
    if (dev_cmd_sim(command, &sim_status, output + 2, capacity - 2, &sim_length)) {
        output[0] = sim_status >> 8; output[1] = sim_status;
        renewed = app_timer_cnt_get();
        return result(200, sim_length + 2);
    }
#endif
    if (command != DATA_CMD_MF1_DARKSIDE_STEP && command != DATA_CMD_MF1_CHECK_KEYS_ON_BLOCK &&
        command != DATA_CMD_MF1_CAPTURE_SESSION) mf1_darkside_reset();
    renewed = app_timer_cnt_get();
    uint16_t status, length = 0;
    if (sniff_call) {
        status = hf_sniff_command(command == DATA_CMD_HF15_SNIFF_LIVE,
            (uint16_t)size, body, output + 2, (uint16_t)(capacity - 2), &length);
    } else if (command == DATA_CMD_MF1_BATCH) {
        status = classic_batch_request(body, size, output + 2, capacity - 2, &length);
    } else if (command == DATA_CMD_ENTER_BOOTLOADER) {
        /* The reset happens before a response can be framed; the caller only
         * needs the device to come back as the bootloader. */
        nfca_session_close();
        hf_radio_release();
        sd_power_gpregret_clr(0, 0xffffffff);
        sd_power_gpregret_set(0, 0xb1);
        nrf_pwr_mgmt_shutdown(NRF_PWR_MGMT_SHUTDOWN_GOTO_DFU);
        status = STATUS_SUCCESS;
    } else if (command == DATA_CMD_DESFIRE_READER) {
        status = desfire_reader_command(size, body, output + 2, &length);
    } else if (hf_reader_supports(command)) {
        status = hf_reader_command(command, size, body, output + 2, capacity - 2, &length);
    } else if (command >= DATA_CMD_EM410X_SCAN) {
        nfca_session_close();
        status = hf_radio_release()
            ? web_lf_command(command, size, body, output + 2, &length)
            : STATUS_HF_ERR_STAT;
    } else if (command == DATA_CMD_MF1_CAPTURE_SESSION) {
        if (size != 1 || body[0] > 2) return result(400, 0);
        if (body[0] == 0) nfca_session_close();
        if (body[0] == 1) nfca_session_open();
        if (body[0] == 2) { output[2] = nfca_session_active(); length = 1; }
        status = STATUS_SUCCESS;
    } else {
        if (command != DATA_CMD_MF1_COLLECT_OBSERVATIONS && command != DATA_CMD_TYPE2_READ &&
            command != DATA_CMD_MF1_READ_SECTOR &&
            command != DATA_CMD_MF1_DARKSIDE_STEP && command != DATA_CMD_MF1_CHECK_KEYS_ON_BLOCK) nfca_session_close();
        status = nfca_prepare(command, size, body);
        if (status == STATUS_SUCCESS) {
            status = nfca_command(command, size, (uint8_t *)body, output + 2, &length);
            nfca_finish(command);
        }
    }
    renewed = app_timer_cnt_get();
    output[0] = status >> 8; output[1] = status;
    return result(200, length + 2);
}
