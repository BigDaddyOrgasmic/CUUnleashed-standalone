#include "lf_t55xx.h"

#include <stdbool.h>
#include <string.h>
#include "app_status.h"
#include "hex_utils.h"
#include "t55xx_radio.h"
#include "protocols/em410x.h"
#include "protocols/hidprox.h"
#include "protocols/idteck.h"
#include "protocols/ioprox.h"
#include "protocols/jablotron.h"
#include "protocols/pac.h"
#include "protocols/t55xx.h"
#include "protocols/t55xx_decode.h"
#include "protocols/viking.h"
#include "tag_base_type.h"

/* `locked` reads inside an already-powered field so a preceding password
 * command survives; the caller brackets it with t55xx_radio_begin/end. */
static bool snapshot_in(uint8_t *output, t55xx_demod_t *demod, bool locked,
    uint32_t password) {
    memset(output, 0, LF_T55XX_SNAPSHOT_BYTES);
    output[0] = LF_T55XX_VERSION;
    if (!(locked ? t55xx_radio_detect_auth(password, demod) : t55xx_radio_detect(demod))) {
        return false;
    }
    uint32_t confirmation;
    bool read_0 = locked ? t55xx_radio_read_auth(0, password, demod, &confirmation)
                         : t55xx_radio_read(0, demod, &confirmation);
    if (!read_0 || confirmation != demod->configuration) {
        return false;
    }
    output[2] = 1;
    num_to_bytes(confirmation, 4, output + 4);
    bool distinct = false;
    /* Block 7 may contain a password. It is never exported or changed here. */
    for (uint8_t block = 1; block < 7; block++) {
        uint32_t word;
        bool got = locked ? t55xx_radio_read_auth(block, password, demod, &word)
                          : t55xx_radio_read(block, demod, &word);
        if (got) {
            output[2] |= 1u << block;
            num_to_bytes(word, 4, output + 4 + block * 4);
            distinct |= word != demod->configuration;
        }
    }
    /* A read-only broadcast tag ignores direct-access commands. Its unchanged
     * stream must not be mistaken for successful reads of several blocks. */
    if (!distinct || (output[2] & 7) != 7) {
        memset(output + 1, 0, LF_T55XX_SNAPSHOT_BYTES - 1);
        return false;
    }
    output[1] = 1;
    return true;
}

static bool snapshot(uint8_t *output, t55xx_demod_t *demod) {
    for (unsigned attempt = 0; attempt < 2; attempt++) {
        if (snapshot_in(output, demod, false, 0)) {
            return true;
        }
    }
    return false;
}

static uint32_t fingerprint(const uint8_t *snapshot_data, unsigned count) {
    uint32_t hash = 2166136261u;
    /* Unused words may be unreadable (for example a constant NRZ reply).
     * Bind only words the plan needs, so optional read failures cannot expire it. */
    for (unsigned i = 0; i < 4 + count * 4; i++) {
        uint8_t value = i == 3 ? 0 : snapshot_data[i];
        if (i == 2) {
            value &= (1u << count) - 1;
        }
        hash = (hash ^ value) * 16777619u;
    }
    return hash;
}

/* Bit rate -> config field (bits 18..20); 0 asks for the RF/64 default. */
static uint8_t clock_index(uint8_t clock) {
    static const uint8_t clocks[] = {8, 16, 32, 40, 50, 64, 100, 128};
    if (clock == 0) {
        return 5;
    }
    for (unsigned i = 0; i < sizeof(clocks); i++) {
        if (clocks[i] == clock) {
            return (uint8_t)i;
        }
    }
    return UINT8_MAX;
}

static uint8_t encode_image(uint16_t type, uint8_t clock, const uint8_t *data,
    unsigned length, uint32_t *blocks) {
    switch (type) {
        case TAG_TYPE_EM410X: {
            uint8_t index = clock_index(clock);
            if (length != 5 || index == UINT8_MAX) {
                return 0;
            }
            em410x_t55xx_writer((uint8_t *)data, blocks);
            blocks[0] &= ~(7u << 18);
            blocks[0] |= (uint32_t)index << 18;
            return 3;
        }
        case TAG_TYPE_EM410X_ELECTRA:
            return length == 13 ? em410x_electra_t55xx_writer((uint8_t *)data, blocks) : 0;
        case TAG_TYPE_VIKING:
            return length == 4 ? viking_t55xx_writer((uint8_t *)data, blocks) : 0;
        case TAG_TYPE_PAC:
            if (length != 8) {
                return 0;
            }
            for (unsigned i = 0; i < length; i++) {
                if (data[i] < 33 || data[i] > 126) {
                    return 0;
                }
            }
            return pac_t55xx_writer((uint8_t *)data, blocks);
        case TAG_TYPE_JABLOTRON:
            return length == 5 ? jablotron_t55xx_writer((uint8_t *)data, blocks) : 0;
        case TAG_TYPE_IDTECK:
            return length == 8 && !memcmp(data, "IDTK", 4) ?
                idteck_t55xx_writer((uint8_t *)data, blocks) : 0;
        case TAG_TYPE_IOPROX: {
            uint8_t decoded[16];
            if (length != 16 || !ioprox_decode_raw_to_data(data + 4, decoded) ||
                memcmp(decoded, data, 12)) {
                return 0;
            }
            return ioprox_t55xx_writer((uint8_t *)data, blocks);
        }
        case TAG_TYPE_HID_PROX: {
            if (length != 13) {
                return 0;
            }
            wiegand_card_t card = {
                .format = data[0],
                .facility_code = bytes_to_num(data + 1, 4),
                .card_number = bytes_to_num(data + 5, 5),
                .issue_level = data[10],
                .oem = bytes_to_num(data + 11, 2)
            };
            return wiegand_card_valid(&card) ? hidprox_t55xx_writer(&card, blocks) : 0;
        }
        default:
            return 0;
    }
}

/* A password cleaner may leave a blank key behind, so it is tried too. */
static const uint32_t FACTORY_KEYS[] = {0x20206666u, 0x51243648u, 0x19920427u, 0x00000000u};

/* Each radio operation gets its own field cycle: writes issued late in a long
 * powered session are accepted but silently ignored by the tag. */
static bool read_block(uint8_t block, bool locked, uint32_t key,
    const t55xx_demod_t *demod, uint32_t *word) {
    t55xx_radio_begin();
    bool ok = locked ? t55xx_radio_read_auth(block, key, demod, word)
                     : t55xx_radio_read_here(block, demod, word);
    t55xx_radio_end();
    return ok;
}

static void write_block(uint8_t block, bool locked, uint32_t key, uint32_t word) {
    t55xx_radio_begin();
    if (locked) {
        t55xx_radio_write_auth(block, key, word);
    } else {
        t55xx_radio_write_here(block, word);
    }
    t55xx_radio_end();
}

/* The password command opens a protected tag; a full snapshot confirms it. */
static bool try_password(uint32_t key, t55xx_demod_t *demod) {
    uint8_t probe[LF_T55XX_SNAPSHOT_BYTES];
    t55xx_demod_t next = *demod;
    t55xx_radio_begin();
    bool opened = snapshot_in(probe, &next, true, key);
    t55xx_radio_end();
    if (!opened) {
        return false;
    }
    *demod = next;
    return true;
}

static bool unlock(const uint8_t *keys, unsigned count, t55xx_demod_t *demod,
    uint32_t *key) {
    for (unsigned i = 0; i < count; i++) {
        uint32_t candidate = bytes_to_num(keys + i * 4, 4);
        if (try_password(candidate, demod)) {
            *key = candidate;
            return true;
        }
    }
    for (unsigned i = 0; i < sizeof(FACTORY_KEYS) / sizeof(*FACTORY_KEYS); i++) {
        if (try_password(FACTORY_KEYS[i], demod)) {
            *key = FACTORY_KEYS[i];
            return true;
        }
    }
    return false;
}

uint16_t lf_t55xx_command(const uint8_t *request, size_t size,
    uint8_t *output, uint16_t *length) {
    *length = 0;
    if (size < 7 || request[0] != LF_T55XX_VERSION || request[1] > 6 ||
        (request[2] & ~(LF_T55XX_FLAG_NO_PASSWORD | LF_T55XX_FLAG_SET_PASSWORD)) ||
        bytes_to_num(request + 3, 4) != 0) {
        return STATUS_PAR_ERR;
    }
    unsigned operation = request[1];
    unsigned flags = request[2];
    uint32_t desired[8] = {0};
    uint8_t count = 0;
    unsigned data_length = 0;
    const uint8_t *old_keys = NULL;
    unsigned old_count = 0;
    unsigned fingerprint_at = 0;
    uint32_t new_password = 0;
    if (operation == 5) {
        /* Clear every page-1 lock bit: bench recovery for frozen blocks. */
        if (size != 7) {
            return STATUS_PAR_ERR;
        }
        t55xx_radio_write_page(1, 0, 0);
        *length = 0;
        return STATUS_LF_TAG_OK;
    }
    if (operation == 4) {
        /* Page 1 blocks 1 and 2 are the Atmel trace words. Block 0 there is a
         * mirror of the page-0 configuration, so it tells nothing new. */
        if (size != 7) {
            return STATUS_PAR_ERR;
        }
        t55xx_demod_t page_demod;
        snapshot(output, &page_demod);
        for (unsigned i = 0; i < 2; i++) {
            uint32_t word = 0;
            t55xx_radio_read_page(1, (uint8_t)(i + 1), &page_demod, &word);
            num_to_bytes(word, 4, output + i * 4);
        }
        *length = 8;
        return STATUS_LF_TAG_OK;
    }
    if (operation == 6) {
        /* Bench: one capture as min/max plus a decimated raw slice starting at
         * the optional sample offset. */
        uint32_t start = size > 7 ? bytes_to_num(request + 7, 2) : 0;
        return t55xx_radio_dump(output, length, start, 8) ? STATUS_LF_TAG_OK : STATUS_CMD_ERR;
    }
    if (operation == 0 || operation == 3) {
        if (size != 7) {
            return STATUS_PAR_ERR;
        }
        if (operation == 3) {
            /* Radio counters for the authenticated path, for bench diagnosis. */
            uint32_t counters[8] = {0};
            t55xx_radio_debug(counters);
            for (unsigned i = 0; i < 8; i++) {
                num_to_bytes(counters[i], 4, output + i * 4);
            }
            *length = 32;
            return STATUS_LF_TAG_OK;
        }
    } else {
        if (size < 12) {
            return STATUS_PAR_ERR;
        }
        data_length = request[10];
        unsigned tail = 11 + data_length;
        old_count = request[tail];
        unsigned tail_length = 1 + old_count * 4u;
        if (old_count > LF_T55XX_MAX_KEYS ||
            size < tail + tail_length + (flags & LF_T55XX_FLAG_SET_PASSWORD ? 4u : 0u)) {
            return STATUS_PAR_ERR;
        }
        old_keys = request + tail + 1;
        if (flags & LF_T55XX_FLAG_SET_PASSWORD) {
            new_password = bytes_to_num(request + tail + tail_length, 4);
        }
        fingerprint_at = tail + tail_length + (flags & LF_T55XX_FLAG_SET_PASSWORD ? 4u : 0u);
        if (size != tail + tail_length + (flags & LF_T55XX_FLAG_SET_PASSWORD ? 4u : 0u) +
                (operation == 2 ? 4u : 0u)) {
            return STATUS_PAR_ERR;
        }
        count = encode_image(bytes_to_num(request + 7, 2), request[9], request + 11, data_length, desired);
        if (count < 2 || count > 7) {
            return STATUS_PAR_ERR;
        }
    }
    if (operation == 6) {
        /* Bench: one capture as min/max plus a decimated raw slice starting at
         * the optional sample offset. */
        uint32_t start = size > 7 ? bytes_to_num(request + 7, 2) : 0;
        return t55xx_radio_dump(output, length, start, 8) ? STATUS_LF_TAG_OK : STATUS_CMD_ERR;
    }
    t55xx_demod_t demod;
    bool detected = snapshot(output, &demod);
    *length = LF_T55XX_SNAPSHOT_BYTES;
    if (operation == 0) {
        /* A scan reports what it can see. A protected tag answers nothing but
         * its broadcast until a key lands, so try the factory candidates when
         * the password switch asked for it. */
        if (!detected && (flags & LF_T55XX_FLAG_SET_PASSWORD) &&
            (demod.configuration & T5577_PWD)) {
            uint32_t probe_key = 0;
            if (unlock(old_keys, old_count, &demod, &probe_key)) {
                t55xx_radio_begin();
                bool opened = snapshot_in(output, &demod, true, probe_key);
                t55xx_radio_end();
                if (!opened) {
                    memset(output, 0, LF_T55XX_SNAPSHOT_BYTES);
                    output[0] = LF_T55XX_VERSION;
                }
            }
        }
        return STATUS_LF_TAG_OK;
    }
    /* A blank tag transmits a constant stream, which has no verifiable
     * polarity and therefore never detects. That is the normal state of a tag
     * about to be written, so an unreadable configuration means blank unless
     * the password bit says the tag is merely closed. */
    uint32_t active_key = 0;
    bool locked_mode = false;
    bool blank_mode = false;
    /* A config word decoded from a constant stream is garbage, so only a valid
     * one may route to the login; everything else is treated as blank. */
    bool config_known = t55xx_configuration_valid(demod.configuration,
        demod.clock_cycles, demod.modulation);
    if (!detected) {
        if (config_known && (demod.configuration & T5577_PWD)) {
            if (!unlock(old_keys, old_count, &demod, &active_key)) {
                return STATUS_LF_TAG_LOGIN_REQUIRED;
            }
            locked_mode = true;
        } else {
            blank_mode = true;
        }
    }
    if (locked_mode) {
        t55xx_radio_begin();
        bool opened = snapshot_in(output, &demod, true, active_key);
        t55xx_radio_end();
        if (!opened) {
            return STATUS_CMD_ERR;
        }
    }
    /* Only the format fields change. Extended, AOR and OTP configurations
     * require separate tools. */
    if (!blank_mode && (demod.configuration & (0x20000u | 0x200u | 0x100u))) {
        return STATUS_NOT_IMPLEMENTED;
    }
    bool set_password = (flags & LF_T55XX_FLAG_SET_PASSWORD) != 0;
    const uint32_t preserved = 0xf0000000u | T5577_POR_DELAY;
    if (blank_mode) {
        desired[0] |= T5577_POR_DELAY;
    } else {
        desired[0] = (desired[0] & ~preserved) | (demod.configuration & preserved);
    }
    if (set_password) {
        desired[0] |= T5577_PWD;
    } else {
        desired[0] &= ~T5577_PWD;
    }
    uint32_t existing_password = 0;
    bool password_readable = !blank_mode &&
        read_block(7, locked_mode, active_key, &demod, &existing_password);
    uint32_t wanted_password = set_password ? new_password : 0;
    unsigned required = (1u << count) - 1;
    if (!blank_mode && (output[2] & required) != required) {
        return STATUS_CMD_ERR;
    }
    /* A blank tag has no observed modulation; the word about to be written is
     * the only source. */
    unsigned verifiable_mod = blank_mode ? ((desired[0] >> 12) & 31) : demod.modulation;
    if (verifiable_mod <= 1 || ((desired[0] >> 12) & 31) <= 1) {
        for (unsigned block = 1; block < count; block++) {
            if (desired[block] == 0 || desired[block] == UINT32_MAX) {
                /* Verify data both before and after the configuration changes.
                 * A constant NRZ/PSK1 envelope has no verifiable polarity. */
                return STATUS_NOT_IMPLEMENTED;
            }
        }
    }
    uint32_t target_fingerprint = fingerprint(output, count);
    bool unchanged = true;
    for (unsigned block = 0; block < count; block++) {
        unchanged &= bytes_to_num(output + 4 + block * 4, 4) == desired[block];
    }
    /* An unreadable block 7 forces a write; equality alone does not. */
    unchanged &= password_readable && existing_password == wanted_password;
    output[3] = unchanged ? 1 : 0;
    output[36] = count;
    for (unsigned block = 0; block < 7; block++) {
        num_to_bytes(desired[block], 4, output + 37 + block * 4);
    }
    num_to_bytes(target_fingerprint, 4, output + 65);
    *length = LF_T55XX_PLAN_BYTES;
    if (operation == 1) {
        return STATUS_LF_TAG_OK;
    }
    if (bytes_to_num(request + fingerprint_at, 4) != target_fingerprint) {
        return STATUS_BUSY;
    }
    if (unchanged) {
        return STATUS_LF_TAG_OK;
    }
    /* On a blank tag nothing is readable before the configuration lands, so it
     * goes first and the tag is re-detected; a change keeps the safe order of
     * data first and configuration last. */
    bool config_written = false;
    if (blank_mode) {
        write_block(0, false, 0, desired[0]);
        uint8_t fresh_output[LF_T55XX_SNAPSHOT_BYTES];
        t55xx_demod_t fresh;
        if (snapshot(fresh_output, &fresh)) {
            demod = fresh;
        }
        config_written = true;
    }
    for (uint8_t block = 1; block < count; block++) {
        if (bytes_to_num(output + 4 + block * 4, 4) == desired[block]) {
            continue;
        }
        write_block(block, locked_mode, active_key, desired[block]);
        uint32_t actual;
        bool matches = false;
        for (unsigned attempt = 0; attempt < 2 && !matches; attempt++) {
            matches = read_block(block, locked_mode, active_key, &demod, &actual) &&
                actual == desired[block];
        }
        if (!matches) {
            return STATUS_CMD_ERR;
        }
    }
    /* Block 7 lands before the configuration, so a tag that ends up protected
     * already carries the key that reopens it. The chip switches to the new key
     * immediately, so every later frame has to carry that one. */
    uint32_t frame_key = active_key;
    /* Block 7 is written whenever its value cannot be confirmed: on a blank tag
     * it is unreadable, and leaving a blank key behind would make the tag open. */
    if (!password_readable || existing_password != wanted_password) {
        write_block(7, locked_mode, frame_key, wanted_password);
        if (locked_mode) {
            frame_key = wanted_password;
        }
    }
    /* Commit the new modulation last, after checking every data block under
     * the old configuration. Never repeat a write after an uncertain result. */
    if (!config_written && desired[0] != demod.configuration) {
        write_block(0, locked_mode, frame_key, desired[0]);
    }
    uint8_t verified[LF_T55XX_SNAPSHOT_BYTES];
    bool complete = false;
    for (unsigned attempt = 0; attempt < 2 && !complete; attempt++) {
        if (set_password) {
            /* Password mode lives inside one field window: log in, then read. */
            t55xx_radio_begin();
            complete = snapshot_in(verified, &demod, true, wanted_password);
            t55xx_radio_end();
            if (!complete) {
                continue;
            }
        } else {
            complete = snapshot(verified, &demod);
            if (!complete) {
                continue;
            }
        }
        for (unsigned block = 0; block < count && complete; block++) {
            complete = (verified[2] & (1u << block)) &&
                bytes_to_num(verified + 4 + block * 4, 4) == desired[block];
        }
    }
    if (!complete) {
        return STATUS_CMD_ERR;
    }
    memcpy(output, verified, sizeof(verified));
    output[3] = 2;
    return STATUS_LF_TAG_OK;
}
