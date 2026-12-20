#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include "lf_125khz_radio.h"
#include "protocols/t55xx.h"
#include "protocols/t55xx_decode.h"
#include "rf_workspace.h"
#include "t55xx_radio.h"
#include "bsp_time.h"
#include "nrfx_saadc.h"
#include "timeslot.h"

/* The physical frame is only visible through the delays the radio sleeps
 * between gaps: 376 us is a one, 120 us a zero, and a 240 us start gap opens
 * a new timeslot. The chip times the pulses against the carrier, so these are
 * absolute: a frame must not change with the tag's bit rate. */
#define START_GAP_US 240
#define WRITE_GAP_US 136
#define ZERO_US 120
#define ONE_US 376

static uint32_t delays[512];
static unsigned delay_count;

#define CAPTURE_SAMPLES RF_LF_CAPTURE_SAMPLES

static uint8_t frame[80];
static unsigned frame_bits;
static unsigned frames;
static bool in_frame;

static unsigned capture_arms;
static bool detect_succeeds = true;
static uint32_t reply_word = 0x00148050;

static uint16_t workspace[CAPTURE_SAMPLES];
nrfx_pwm_t m_pwm;
static nrf_saadc_value_t adc_values[64];
static volatile uint32_t timer_time;

void bsp_delay_us(uint32_t us) {
    if (delay_count < sizeof(delays) / sizeof(*delays)) {
        delays[delay_count++] = us;
    }
    if (us == START_GAP_US) {
        in_frame = true;
        frame_bits = 0;
        frames++;
    } else if (us == ONE_US) {
        assert(in_frame && frame_bits < sizeof(frame));
        frame[frame_bits++] = 1;
    } else if (us == ZERO_US) {
        assert(in_frame && frame_bits < sizeof(frame));
        frame[frame_bits++] = 0;
    }
}

void bsp_delay_ms(uint16_t nms) {
    (void)nms;
}

void bsp_wdt_feed(void) {}

void bsp_timer_reset(void) {
    timer_time = 0;
}

autotimer *bsp_obtain_timer(uint32_t initial) {
    static autotimer timer;
    timer.time = initial;
    return &timer;
}

void bsp_return_timer(autotimer *timer) {
    (void)timer;
}

void nrf_gpio_cfg_output(uint32_t pin) {
    (void)pin;
}

void nrf_gpio_pin_clear(uint32_t pin) {
    (void)pin;
}

void nrfx_pwm_stop(nrfx_pwm_t *pwm, bool wait) {
    (void)pwm;
    (void)wait;
}

void start_lf_125khz_radio(void) {}

void stop_lf_125khz_radio(void) {}

uint16_t *rf_lf_workspace(void) {
    return workspace;
}

/* Samples are handed over synchronously: a frame that arms the capture fills
 * the window before the caller's wait loop looks at it, so the loop only spins
 * when the capture was never armed at all. */
void lf_125khz_radio_saadc_enable(lf_adc_callback_t cb) {
    capture_arms++;
    for (unsigned left = CAPTURE_SAMPLES; left > 0; left -= 64) {
        cb(adc_values, 64);
    }
}

void lf_125khz_radio_saadc_disable(void) {}

void request_timeslot(uint32_t time_us, timeslot_callback_t callback) {
    (void)time_us;
    callback();
}

bool t55xx_read_samples(const uint16_t *samples, size_t count,
    const t55xx_demod_t *demod, uint32_t *word) {
    (void)samples;
    if (count != CAPTURE_SAMPLES || demod->clock_cycles == 0) {
        return false;
    }
    *word = reply_word;
    return true;
}

bool t55xx_detect_samples(const uint16_t *samples, size_t count, t55xx_demod_t *demod,
    void (*keepalive)(void)) {
    (void)samples;
    (void)keepalive;
    if (!detect_succeeds || count != CAPTURE_SAMPLES) {
        return false;
    }
    demod->configuration = reply_word;
    demod->modulation = 1;
    demod->clock_cycles = 64;
    demod->sample_offset = 16;
    return true;
}

/* Password frames: opcode, 32-bit key, lock bit, 32-bit data on a write, address.
 * Plain frames: opcode, lock bit, 32-bit data on a write, address. */
/* `lock` only says whether a data word follows; the bit itself is 0. */
static unsigned expect_frame(uint8_t *out, uint32_t word, bool lock, uint8_t block,
    bool password) {
    unsigned at = 0;
    out[at++] = (T5577_OPCODE_PAGE0 >> 1) & 1;
    out[at++] = T5577_OPCODE_PAGE0 & 1;
    if (password) {
        for (unsigned i = 32; i > 0; i--) {
            out[at++] = (word >> (i - 1)) & 1;
        }
        out[at++] = lock;
    } else {
        out[at++] = 0;
        for (unsigned i = lock ? 32 : 0; i > 0; i--) {
            out[at++] = (word >> (i - 1)) & 1;
        }
    }
    for (unsigned i = 3; i > 0; i--) {
        out[at++] = (block >> (i - 1)) & 1;
    }
    return at;
}

/* A login and its data share one frame: opcode, key, lock 1, data, address. */
static unsigned expect_auth_write(uint8_t *out, uint32_t key, uint32_t data, uint8_t block) {
    unsigned at = 0;
    out[at++] = (T5577_OPCODE_PAGE0 >> 1) & 1;
    out[at++] = T5577_OPCODE_PAGE0 & 1;
    for (unsigned i = 32; i > 0; i--) {
        out[at++] = (key >> (i - 1)) & 1;
    }
    out[at++] = 0;
    for (unsigned i = 32; i > 0; i--) {
        out[at++] = (data >> (i - 1)) & 1;
    }
    for (unsigned i = 3; i > 0; i--) {
        out[at++] = (block >> (i - 1)) & 1;
    }
    return at;
}

static void expect_last(uint8_t *expected, unsigned length) {
    assert(frame_bits == length);
    assert(memcmp(frame, expected, length) == 0);
}

static void expect_last_frame(uint32_t word, bool lock, uint8_t block, bool password) {
    uint8_t expected[80];
    expect_last(expected, expect_frame(expected, word, lock, block, password));
}

static void expect_last_auth_write(uint32_t key, uint32_t data, uint8_t block) {
    uint8_t expected[80];
    expect_last(expected, expect_auth_write(expected, key, data, block));
}

int main(void) {
    /* The caller has decoded nothing yet; the detect has to work regardless. */
    t55xx_demod_t demod = {0};
    uint32_t word;

    assert(t55xx_radio_detect_auth(0x20206666u, &demod));
    assert(capture_arms == 1);
    assert(frames == 1);
    expect_last_frame(0x20206666u, false, 0, true);
    assert(demod.clock_cycles == 64);

    /* A read login carries the key and still delivers the requested block. */
    assert(t55xx_radio_read_auth(0, 0x20206666u, &demod, &word));
    assert(capture_arms == 2);
    expect_last_frame(0x20206666u, false, 0, true);
    assert(word == reply_word);

    /* The requested address decides which block comes back, not a fixed 7. */
    assert(t55xx_radio_read_auth(5, 0x20206666u, &demod, &word));
    assert(capture_arms == 3);
    expect_last_frame(0x20206666u, false, 5, true);

    /* A plain write keeps its shape and arms nothing. */
    t55xx_radio_write(3, 0xDEADBEEFu);
    assert(capture_arms == 3);
    expect_last_frame(0xDEADBEEFu, true, 3, false);

    /* A login on its own programs block 7 and arms nothing. */
    t55xx_radio_password(0x12345678u);
    assert(capture_arms == 3);
    expect_last_auth_write(0x12345678u, 0x12345678u, 7);

    /* Changing the key keeps the old one in the frame and writes the new one. */
    t55xx_radio_write_auth(7, 0x12345678u, 0xA5A5A5A5u);
    assert(capture_arms == 3);
    expect_last_auth_write(0x12345678u, 0xA5A5A5A5u, 7);

    /* The frame is absolute: 240 us start gap, 376 us one, 120 us zero and a
     * 136 us gap, whatever the tag's rate. Doubling all four breaks RF/32. */
    delay_count = 0;
    t55xx_radio_write(0, 0x80000000u);
    assert(delay_count == 77);
    assert(delays[0] == START_GAP_US);
    assert(delays[1] == ONE_US && delays[2] == WRITE_GAP_US);
    assert(delays[3] == ZERO_US && delays[4] == WRITE_GAP_US);
    assert(delays[5] == ZERO_US && delays[6] == WRITE_GAP_US);
    assert(delays[7] == ONE_US && delays[8] == WRITE_GAP_US);

    /* A failed decode is retried once and both the capture and the counters
     * see it; the asked block is 0, so a blank tag has something to answer. */
    uint32_t counters[8];
    detect_succeeds = false;
    unsigned arms = capture_arms;
    assert(!t55xx_radio_detect(&demod));
    assert(capture_arms == arms + 2);
    expect_last_frame(0, false, 0, false);
    t55xx_radio_debug(counters);
    assert(counters[6] == 2 && counters[7] == 0);
    detect_succeeds = true;
    assert(t55xx_radio_detect(&demod));
    assert(capture_arms == arms + 3);
    t55xx_radio_debug(counters);
    assert(counters[6] == 3 && counters[7] == 1);

    return 0;
}
