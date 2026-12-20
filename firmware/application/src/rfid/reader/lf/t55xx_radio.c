#include <stdbool.h>
#include <string.h>
#include "bsp_delay.h"
#include "bsp_time.h"
#include "bsp_wdt.h"
#include "hw_connect.h"
#include "lf_125khz_radio.h"
#include "nrf_gpio.h"
#include "protocols/t55xx.h"
#include "t55xx_radio.h"
#include "timeslot.h"
#include "rf_workspace.h"

#define CAPTURE_SAMPLES RF_LF_CAPTURE_SAMPLES
#define CAPTURE_TIMEOUT_MS 250
#define FIELD_SETTLE_MS 75
#define PROGRAM_SETTLE_MS 12
/* Frame timing is expressed in field clocks (Tc) but always runs at the field
 * period: the chip times the pulses against the carrier, so the same absolute
 * frame is valid at every bit rate. The rate only selects the uplink decode. */
#define TC_US 8
/* Taken from PM3's fixed-bit-length timings (29..31 / 17..20 / 15..18 / 47..50
 * field clocks); the chip times the gaps, so these matter more than the period. */
#define START_GAP_US (30 * TC_US)
#define WRITE_GAP_US (17 * TC_US)
#define ZERO_US (15 * TC_US)
#define ONE_US (47 * TC_US)

static uint16_t *samples;
static volatile size_t sample_count;
static volatile bool capture_active;

static struct {
    uint8_t block;
    bool page;
    bool write;
    /* Password commands carry a 1 in the sequence bit that follows the
     * opcode; a plain page-0 write leaves it 0. */
    bool password;
    uint32_t word;
    uint32_t data;
} transfer;

static uint32_t sdebug[8];

static void capture(nrf_saadc_value_t *values, size_t count) {
    for (size_t i = 0; capture_active && i < count && sample_count < CAPTURE_SAMPLES; i++) {
        int value = values[i];
        if (value < 0) {
            value = 0;
        }
        if (value > 16383) {
            value = 16383;
        }
        samples[sample_count++] = (uint16_t)value;
    }
}

static void gap(unsigned microseconds) {
    nrfx_pwm_stop(&m_pwm, true);
    nrf_gpio_cfg_output(LF_ANT_DRIVER);
    nrf_gpio_pin_clear(LF_ANT_DRIVER);
    bsp_delay_us(microseconds);
    start_lf_125khz_radio();
}

static void send_bit(bool bit) {
    bsp_delay_us(bit ? ONE_US : ZERO_US);
    gap(WRITE_GAP_US);
}

static void send_bits(uint32_t value, unsigned bits) {
    for (unsigned i = bits; i > 0; i--) {
        send_bit((value >> (i - 1)) & 1);
    }
}

static void exchange_timeslot(void) {
    gap(START_GAP_US);
    send_bits(transfer.page ? T5577_OPCODE_PAGE1 : T5577_OPCODE_PAGE0, 2);
    if (transfer.password) {
        /* A password command carries the 32-bit password straight after the
         * opcode, then the lock bit, the data on a write and the address
         * (lf_t55xx_data.c:49). */
        send_bits(transfer.word, 32);
        send_bit(false);
        if (transfer.write) {
            send_bits(transfer.data, 32);
        }
        send_bits(transfer.block, 3);
    } else {
        /* The lock bit means "lock this block after programming", not "write":
         * with 1 every written block becomes read-only for good. Data marks a
         * write, so 0 stays correct here, as in PM3 and lf_t55xx_data.c. */
        send_bit(false);
        if (transfer.write) {
            send_bits(transfer.word, 32);
        }
        send_bits(transfer.block, 3);
    }
    if (!transfer.write) {
        /* Every read arms the capture, password or not: a login that returns
         * before this point leaves the caller waiting for samples that never
         * come. Start DMA at the same point after every command. Repeated
         * 32-bit block replies alone cannot identify a word's rotational
         * alignment. */
        sample_count = 0;
        capture_active = true;
        lf_125khz_radio_saadc_enable(capture);
    }
}

/* A command issued while the field is already on: password mode only lives
 * inside one field-on window, so logins and their reads must not power down. */
static bool read_capture_here(uint8_t block) {
    samples = rf_lf_workspace();
    transfer.block = block;
    transfer.page = false;
    transfer.write = false;
    transfer.password = false;
    capture_active = false;
    sample_count = 0;
    request_timeslot(40000, exchange_timeslot);
    autotimer *timer = bsp_obtain_timer(0);
    while (sample_count < CAPTURE_SAMPLES && NO_TIMEOUT_1MS(timer, CAPTURE_TIMEOUT_MS)) {
        bsp_wdt_feed();
    }
    bsp_return_timer(timer);
    capture_active = false;
    lf_125khz_radio_saadc_disable();
    sdebug[4] = sample_count;
    if (sample_count != CAPTURE_SAMPLES) {
        sdebug[1]++;
        return false;
    }
    sdebug[0]++;
    return true;
}

static bool read_capture(uint8_t block) {
    start_lf_125khz_radio();
    bsp_delay_ms(FIELD_SETTLE_MS);
    bool captured = read_capture_here(block);
    stop_lf_125khz_radio();
    return captured;
}

void t55xx_radio_begin(void) {
    start_lf_125khz_radio();
    bsp_delay_ms(FIELD_SETTLE_MS);
}

void t55xx_radio_end(void) {
    stop_lf_125khz_radio();
}

void t55xx_radio_password_here(uint32_t word) {
    transfer.block = 7;
    transfer.page = false;
    transfer.word = word;
    transfer.data = word;
    transfer.write = true;
    transfer.password = true;
    request_timeslot(40000, exchange_timeslot);
    bsp_delay_ms(PROGRAM_SETTLE_MS);
}

/* The key rides in the frame, so no separate login is needed. */
void t55xx_radio_write_auth(uint8_t block, uint32_t password, uint32_t word) {
    transfer.block = block;
    transfer.page = false;
    transfer.word = password;
    transfer.data = word;
    transfer.write = true;
    transfer.password = true;
    request_timeslot(40000, exchange_timeslot);
    bsp_delay_ms(PROGRAM_SETTLE_MS);
}

void t55xx_radio_debug(uint32_t *out) {
    memcpy(out, sdebug, sizeof(sdebug));
}

/* A locked tag needs the password inside the same frame as the read. */
static bool capture_auth(uint8_t block, uint32_t password) {
    samples = rf_lf_workspace();
    transfer.block = block;
    transfer.page = false;
    transfer.word = password;
    transfer.write = false;
    transfer.password = true;
    capture_active = false;
    sample_count = 0;
    sdebug[5]++;
    request_timeslot(40000, exchange_timeslot);
    autotimer *timer = bsp_obtain_timer(0);
    while (sample_count < CAPTURE_SAMPLES && NO_TIMEOUT_1MS(timer, CAPTURE_TIMEOUT_MS)) {
        bsp_wdt_feed();
    }
    bsp_return_timer(timer);
    capture_active = false;
    lf_125khz_radio_saadc_disable();
    sdebug[4] = sample_count;
    if (sample_count != CAPTURE_SAMPLES) {
        sdebug[1]++;
        return false;
    }
    sdebug[0]++;
    return true;
}

/* Page 1 carries the lock bits and the trace word; page 0 cannot reach them. */
bool t55xx_radio_read_page(uint8_t page, uint8_t block, const t55xx_demod_t *demod,
    uint32_t *word) {
    for (unsigned attempt = 0; attempt < 2; attempt++) {
        samples = rf_lf_workspace();
        start_lf_125khz_radio();
        bsp_delay_ms(FIELD_SETTLE_MS);
        transfer.block = block;
        transfer.page = page;
        transfer.write = false;
        transfer.password = false;
        capture_active = false;
        sample_count = 0;
        request_timeslot(40000, exchange_timeslot);
        autotimer *timer = bsp_obtain_timer(0);
        while (sample_count < CAPTURE_SAMPLES && NO_TIMEOUT_1MS(timer, CAPTURE_TIMEOUT_MS)) {
            bsp_wdt_feed();
        }
        bsp_return_timer(timer);
        capture_active = false;
        lf_125khz_radio_saadc_disable();
        stop_lf_125khz_radio();
        if (sample_count == CAPTURE_SAMPLES &&
            t55xx_read_samples(samples, sample_count, demod, word)) {
            return true;
        }
    }
    return false;
}

bool t55xx_radio_read_auth(uint8_t block, uint32_t password,
    const t55xx_demod_t *demod, uint32_t *word) {
    for (unsigned attempt = 0; attempt < 2; attempt++) {
        if (capture_auth(block, password) &&
            t55xx_read_samples(samples, sample_count, demod, word)) {
            sdebug[3]++;
            return true;
        }
    }
    return false;
}

/* Decoding blocks needs the alignment and levels only the detect supplies. */
bool t55xx_radio_detect_auth(uint32_t password, t55xx_demod_t *demod) {
    for (unsigned attempt = 0; attempt < 2; attempt++) {
        if (capture_auth(0, password) &&
            t55xx_detect_samples(samples, sample_count, demod, bsp_wdt_feed)) {
            sdebug[2]++;
            return true;
        }
    }
    return false;
}

bool t55xx_radio_read_here(uint8_t block,
    const t55xx_demod_t *demod, uint32_t *word) {
    for (unsigned attempt = 0; attempt < 2; attempt++) {
        if (read_capture_here(block) &&
            t55xx_read_samples(samples, sample_count, demod, word)) {
            return true;
        }
    }
    return false;
}

bool t55xx_radio_detect_here(t55xx_demod_t *demod) {
    samples = rf_lf_workspace();
    return read_capture_here(0) &&
        t55xx_detect_samples(samples, sample_count, demod, bsp_wdt_feed);
}

void t55xx_radio_password(uint32_t password) {
    t55xx_radio_begin();
    t55xx_radio_password_here(password);
    t55xx_radio_end();
}

bool t55xx_radio_read(uint8_t block,
    const t55xx_demod_t *demod, uint32_t *word) {
    for (unsigned attempt = 0; attempt < 2; attempt++) {
        if (read_capture(block) &&
            t55xx_read_samples(samples, sample_count, demod, word)) {
            return true;
        }
    }
    return false;
}

void t55xx_radio_write_here(uint8_t block, uint32_t word) {
    transfer.block = block;
    transfer.page = false;
    transfer.word = word;
    transfer.write = true;
    transfer.password = false;
    request_timeslot(40000, exchange_timeslot);
    bsp_delay_ms(PROGRAM_SETTLE_MS);
}

/* Page-1 write, used to clear lock bits. */
void t55xx_radio_write_page(uint8_t page, uint8_t block, uint32_t word) {
    transfer.block = block;
    transfer.page = page;
    transfer.word = word;
    transfer.write = true;
    transfer.password = false;
    start_lf_125khz_radio();
    bsp_delay_ms(FIELD_SETTLE_MS);
    request_timeslot(40000, exchange_timeslot);
    bsp_delay_ms(PROGRAM_SETTLE_MS);
    stop_lf_125khz_radio();
}

void t55xx_radio_write(uint8_t block, uint32_t word) {
    t55xx_radio_begin();
    t55xx_radio_write_here(block, word);
    t55xx_radio_end();
}

/* Bench aid: one capture, handed back as min/max plus the thresholded envelope
 * packed one bit per sample. The HTTP reply buffer is only 512 bytes, so the
 * slice stays at 36 bytes: at the given stride that is about one byte per bit
 * at RF/64. */
bool t55xx_radio_dump(uint8_t *out, uint16_t *length, size_t start, size_t stride) {
    samples = rf_lf_workspace();
    *length = 0;
    if (!out || !stride || !read_capture(0)) {
        return false;
    }
    unsigned minimum = UINT16_MAX;
    unsigned maximum = 0;
    for (size_t i = 0; i < sample_count; i++) {
        if (samples[i] < minimum) minimum = samples[i];
        if (samples[i] > maximum) maximum = samples[i];
    }
    size_t at = 0;
    out[at++] = minimum >> 8;
    out[at++] = minimum;
    out[at++] = maximum >> 8;
    out[at++] = maximum;
    unsigned midpoint = (minimum + maximum) / 2;
    uint8_t accumulator = 0;
    unsigned bit = 0;
    for (size_t i = start; i < sample_count && at < 40; i += stride) {
        accumulator = (uint8_t)((accumulator << 1) | (samples[i] > midpoint));
        if (++bit == 8) {
            out[at++] = accumulator;
            accumulator = 0;
            bit = 0;
        }
    }
    if (bit) {
        out[at++] = (uint8_t)(accumulator << (8 - bit));
    }
    *length = at;
    return true;
}

/* An uninitialised tag broadcasts no configuration (block 0 is not part of the
 * regular-read stream), so it can only be found by asking for block 0 and
 * decoding the answer. The frame does not depend on the tag's rate, so one
 * capture carries every candidate rate; a second attempt covers a marginal
 * first alignment. */
bool t55xx_radio_detect(t55xx_demod_t *demod) {
    samples = rf_lf_workspace();
    for (unsigned attempt = 0; attempt < 2; attempt++) {
        sdebug[6]++;
        if (read_capture(0) && t55xx_detect_samples(samples, sample_count, demod, bsp_wdt_feed)) {
            sdebug[7]++;
            return true;
        }
    }
    return false;
}
