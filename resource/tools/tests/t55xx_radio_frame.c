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
 * between gaps: 432 us is a one, 192 us a zero, and a 240 us start gap opens
 * a new timeslot. Recording them reconstructs the exact bit stream. */
#define START_GAP_US 240
#define ZERO_CYCLES_US 192
#define START_GAP_TC 30
#define ZERO_TC 15
#define ONE_TC 47

#define CAPTURE_SAMPLES RF_LF_CAPTURE_SAMPLES

static uint8_t frame[80];
static unsigned frame_bits;
static unsigned frames;
static bool in_frame;

static unsigned capture_arms;
static uint32_t reply_word = 0x00148050;

static uint16_t workspace[CAPTURE_SAMPLES];
nrfx_pwm_t m_pwm;
static nrf_saadc_value_t adc_values[64];
static volatile uint32_t timer_time;

static uint8_t clock_rate = 64;

void bsp_delay_us(uint32_t us) {
    uint32_t tc = 512u / clock_rate;
    if (us == START_GAP_TC * tc) {
        in_frame = true;
        frame_bits = 0;
        frames++;
    } else if (us == ONE_TC * tc) {
        assert(in_frame && frame_bits < sizeof(frame));
        frame[frame_bits++] = 1;
    } else if (us == ZERO_TC * tc) {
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

/* The real timing function lives in t55xx_radio.c; keep the expected rate in
 * step with it so the recorded bits are classified at the right scale. */
static void use_clock(uint8_t index) {
    static const uint8_t rates[] = {8, 16, 32, 40, 50, 64, 100, 128};
    clock_rate = rates[index & 7];
    t55xx_radio_set_clock(index);
}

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

bool t55xx_detect_samples_rate(const uint16_t *samples, size_t count, t55xx_demod_t *demod,
    void (*keepalive)(void), uint8_t rate) {
    (void)rate;
    return t55xx_detect_samples(samples, count, demod, keepalive);
}

bool t55xx_detect_samples(const uint16_t *samples, size_t count, t55xx_demod_t *demod,
    void (*keepalive)(void)) {
    (void)samples;
    (void)keepalive;
    if (count != CAPTURE_SAMPLES) {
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

    /* At RF/32 every frame stretch must double, or the tag decodes nothing. */
    use_clock(2);
    t55xx_radio_write(1, 0xA5A5A5A5u);
    expect_last_frame(0xA5A5A5A5u, true, 1, false);
    use_clock(1);

    return 0;
}
