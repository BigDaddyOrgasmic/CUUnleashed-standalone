#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include "lf_t55xx.h"
#include "t55xx_radio.h"
#include "app_status.h"
#include "hex_utils.h"
#include "protocols/t55xx.h"
#include "protocols/wiegand.h"

/* A tag that answers like the silicon: block 7 is the password, a protected
 * tag broadcasts only its configuration until the password command lands. */
static uint32_t memory[8];
static uint32_t password;
static bool locked;
static bool unlocked;
static unsigned writes;
static unsigned reads;
static uint8_t order[256];
static bool corrupt_write;
static bool broadcast_only;
static uint8_t unreadable_mask;
static uint32_t lock_bits;
static bool field_on;

bool t55xx_radio_detect(t55xx_demod_t *demod) {
    reads++;
    demod->configuration = memory[0];
    demod->modulation = (memory[0] >> 12) & 31;
    return true;
}

bool t55xx_radio_read(uint8_t block,
    const t55xx_demod_t *demod, uint32_t *word) {
    (void)demod;
    reads++;
    assert(block < 8);
    if (locked && !unlocked) {
        *word = memory[0];
        return true;
    }
    if (unreadable_mask & (1u << block)) {
        return false;
    }
    *word = broadcast_only ? memory[0] : memory[block];
    return true;
}

void t55xx_radio_begin(void) {
    /* Every operation owns its field cycle; nothing nests. */
    assert(!field_on);
    field_on = true;
}
void t55xx_radio_end(void) {
    field_on = false;
    /* A login does not survive the field: every later frame needs the key. */
    unlocked = false;
}
bool t55xx_radio_read_here(uint8_t block, const t55xx_demod_t *demod, uint32_t *word) {
    /* Password mode only survives inside one field-on window. */
    assert(field_on);
    return t55xx_radio_read(block, demod, word);
}
bool t55xx_radio_detect_here(t55xx_demod_t *demod) {
    return t55xx_radio_detect(demod);
}
bool t55xx_radio_read_auth(uint8_t block, uint32_t key, const t55xx_demod_t *demod, uint32_t *word) {
    assert(field_on);
    order[writes++] = 9;
    if (locked && !unlocked && key == password) {
        unlocked = true;
    }
    return t55xx_radio_read(block, demod, word);
}
/* A real configuration is neither erased nor all ones; garbage from a blank
 * stream is not decodable and must not route to a login. */
bool t55xx_configuration_valid(uint32_t word, uint16_t clock, uint8_t modulation) {
    (void)clock;
    (void)modulation;
    return word != 0 && word != UINT32_MAX;
}

bool t55xx_radio_dump(uint8_t *out, uint16_t *length, size_t start, size_t stride) {
    (void)out;
    (void)start;
    (void)stride;
    *length = 0;
    return false;
}

bool t55xx_radio_read_page(uint8_t page, uint8_t block, const t55xx_demod_t *demod, uint32_t *word) {
    (void)page;
    (void)demod;
    *word = block == 1 ? lock_bits : 0;
    return true;
}
bool t55xx_radio_detect_auth(uint32_t key, t55xx_demod_t *demod) {
    uint32_t word;
    return t55xx_radio_read_auth(0, key, demod, &word) && t55xx_radio_detect(demod);
}

void t55xx_radio_password_here(uint32_t word) {
    assert(field_on);
    t55xx_radio_password(word);
}

void t55xx_radio_password(uint32_t word) {
    assert(writes < sizeof(order));
    order[writes++] = 9;
    if (locked && !unlocked && word == password) {
        unlocked = true;
    }
}

void t55xx_radio_write(uint8_t block, uint32_t word) {
    assert(field_on && block < 8 && writes < sizeof(order));
    order[writes++] = block;
    if (locked && !unlocked) {
        return;
    }
    unreadable_mask &= ~(1u << block);
    memory[block] = corrupt_write ? word ^ 1 : word;
    if (block == 7) {
        password = memory[7];
    }
    if (block == 0) {
        locked = (memory[0] & T5577_PWD) != 0;
        unlocked = !locked;
    }
}

/* The field is already on; the fake never power-cycles on its own. */
void t55xx_radio_write_page(uint8_t page, uint8_t block, uint32_t word) {
    /* Page writes are standalone: they own their field cycle. */
    (void)page;
    assert(!field_on);
    field_on = true;
    t55xx_radio_write(block, word);
    field_on = false;
}

void t55xx_radio_write_here(uint8_t block, uint32_t word) {
    assert(field_on);
    t55xx_radio_write(block, word);
}

/* Login and write in one frame. A frame with the wrong key is ignored, even
 * after an earlier login: the chip compares the key in every frame. */
void t55xx_radio_write_auth(uint8_t block, uint32_t key, uint32_t word) {
    assert(field_on);
    order[writes++] = 9;
    if (locked && key != password) {
        return;
    }
    unlocked = true;
    t55xx_radio_write(block, word);
}

void t55xx_radio_debug(uint32_t *out) {
    memset(out, 0, 8 * sizeof(*out));
}

static void reset(void) {
    memset(memory, 0, sizeof(memory));
    memory[0] = 0x00148041;
    memory[1] = 0xff800000;
    memory[2] = 0x0034a800;
    password = 0;
    locked = false;
    unlocked = true;
    writes = 0;
    reads = 0;
    corrupt_write = false;
    broadcast_only = false;
    unreadable_mask = 0;
    field_on = false;
}

/* version 2, operation, flags 0x01, zero reserved, EM410x image, empty
 * old-key tail; a program request appends the fingerprint after it. */
static uint8_t request[32] = {2, 1, 1, 0, 0, 0, 0, 0, 170, 0, 4, 3, 0, 255, 79, 0};

static void fresh(void) {
    reset();
    request[1] = 1;
    request[2] = 1;
    request[15] = 0;
}

static void protect(uint32_t key) {
    password = key;
    memory[7] = key;
    memory[0] |= T5577_PWD;
    locked = true;
    unlocked = false;
}

int main(void) {
    uint8_t output[LF_T55XX_PLAN_BYTES];
    uint16_t length;

    /* A version 1 request and a bad flag byte are both refused. */
    reset();
    request[0] = 1;
    assert(lf_t55xx_command(request, 16, output, &length) == STATUS_PAR_ERR);
    assert(reads == 0 && writes == 0);
    request[0] = 2;
    request[2] = 4;
    assert(lf_t55xx_command(request, 16, output, &length) == STATUS_PAR_ERR);
    assert(reads == 0 && writes == 0);
    request[2] = 1;

    /* A tail that runs past the request is refused before the tag is touched. */
    request[15] = 3;
    assert(lf_t55xx_command(request, 16, output, &length) == STATUS_PAR_ERR);
    assert(reads == 0 && writes == 0);
    request[15] = 9;
    assert(lf_t55xx_command(request, 16, output, &length) == STATUS_PAR_ERR);
    assert(reads == 0 && writes == 0);
    request[15] = 0;

    /* A truncated request and an unknown operation stay refused. */
    assert(lf_t55xx_command(request, 15, output, &length) == STATUS_PAR_ERR);
    assert(reads == 0 && writes == 0);
    request[1] = 3;
    assert(lf_t55xx_command(request, 16, output, &length) == STATUS_PAR_ERR);
    assert(reads == 0 && writes == 0);
    request[1] = 1;

    /* Every EM bit rate survives into the plan; an unknown one is refused. */
    uint8_t em410x[17] = {2, 1, 1, 0, 0, 0, 0, 0, 100, 40, 5, 0xDE, 0xAD, 0xBE, 0xEF, 0xFF, 0};
    assert(lf_t55xx_command(em410x, 17, output, &length) == STATUS_LF_TAG_OK);
    assert(((bytes_to_num(output + 37, 4) >> 18) & 7) == 3);
    em410x[9] = 0;
    assert(lf_t55xx_command(em410x, 17, output, &length) == STATUS_LF_TAG_OK);
    assert(((bytes_to_num(output + 37, 4) >> 18) & 7) == 5);
    em410x[9] = 7;
    assert(lf_t55xx_command(em410x, 17, output, &length) == STATUS_PAR_ERR);

    /* Prepare plans without touching the tag. */
    assert(lf_t55xx_command(request, 16, output, &length) == STATUS_LF_TAG_OK);
    assert(length == LF_T55XX_PLAN_BYTES && writes == 0);
    assert(bytes_to_num(output + 37, 4) == 0x00088041);
    memcpy(request + 16, output + 65, 4);
    request[1] = 2;

    /* A stale fingerprint is busy; a fresh one writes data blocks then the
     * configuration last. */
    memory[2] ^= 1;
    assert(lf_t55xx_command(request, 20, output, &length) == STATUS_BUSY);
    assert(writes == 0);
    memory[2] ^= 1;
    assert(lf_t55xx_command(request, 20, output, &length) == STATUS_LF_TAG_OK);
    assert(output[3] == 2 && writes == 3);
    assert(order[0] == 1 && order[1] == 2 && order[2] == 0);
    assert(memory[0] == 0x00088041);
    assert(memory[1] == 0xf2000003 && memory[2] == 0x00ff4fe9);

    /* Repeating the same programme changes nothing. */
    request[1] = 1;
    assert(lf_t55xx_command(request, 16, output, &length) == STATUS_LF_TAG_OK);
    memcpy(request + 16, output + 65, 4);
    request[1] = 2;
    writes = 0;
    assert(lf_t55xx_command(request, 20, output, &length) == STATUS_LF_TAG_OK);
    assert(writes == 0 && output[3] == 1);

    /* An unreadable block inside the planned range is tolerated. */
    reset();
    request[1] = 1;
    assert(lf_t55xx_command(request, 16, output, &length) == STATUS_LF_TAG_OK);
    memcpy(request + 16, output + 65, 4);
    request[1] = 2;
    unreadable_mask = 1u << 6;
    assert(lf_t55xx_command(request, 20, output, &length) == STATUS_LF_TAG_OK);
    assert(writes == 3 && output[3] == 2 && !(output[2] & unreadable_mask));

    /* A failing read-back stops before the configuration is committed. */
    reset();
    request[1] = 1;
    assert(lf_t55xx_command(request, 16, output, &length) == STATUS_LF_TAG_OK);
    memcpy(request + 16, output + 65, 4);
    request[1] = 2;
    corrupt_write = true;
    assert(lf_t55xx_command(request, 20, output, &length) == STATUS_CMD_ERR);
    assert(writes == 1 && memory[0] == 0x00148041);

    /* A blank tag has no readable configuration; every block still gets written
     * and the tag becomes readable as programming proceeds. */
    reset();
    request[1] = 1;
    memory[0] = 0;
    unreadable_mask = 0x7f;
    assert(lf_t55xx_command(request, 16, output, &length) == STATUS_LF_TAG_OK);
    memcpy(request + 16, output + 65, 4);
    request[1] = 2;
    assert(lf_t55xx_command(request, 20, output, &length) == STATUS_LF_TAG_OK);
    assert(memory[0] == bytes_to_num(output + 37, 4) && output[3] == 2);

    /* A broadcast-only tag looks exactly like a blank one, so it plans; the
     * program run then finds out whether the writes land. */
    reset();
    request[1] = 1;
    broadcast_only = true;
    assert(lf_t55xx_command(request, 16, output, &length) == STATUS_LF_TAG_OK);
    assert(writes == 0);

    /* The text-mode and AOR bits survive the plan. */
    reset();
    memory[0] |= 0x60000000;
    assert(lf_t55xx_command(request, 16, output, &length) == STATUS_LF_TAG_OK);
    assert(bytes_to_num(output + 37, 4) == 0x60088041);

    /* A constant desired word cannot be verified under an NRZ source. */
    reset();
    memory[0] = 0x00080081;
    uint8_t zero_id[20] = {2, 1, 1, 0, 0, 0, 0, 1, 54, 0, 8, 'I', 'D', 'T', 'K', 0, 0, 0, 0, 0};
    assert(lf_t55xx_command(zero_id, sizeof(zero_id), output, &length) == STATUS_NOT_IMPLEMENTED);
    assert(writes == 0);
    wiegand_card_t checkpoint = {.format = HCP32, .card_number = 0xFFFFFF};
    assert(wiegand_card_valid(&checkpoint));
    checkpoint.card_number++;
    assert(!wiegand_card_valid(&checkpoint));
    wiegand_card_t optus = {.format = OPTUS34, .facility_code = 0x7FF, .card_number = 1};
    assert(wiegand_card_valid(&optus));
    optus.facility_code++;
    assert(!wiegand_card_valid(&optus));
    wiegand_card_t smartpass = {.format = SMP34, .facility_code = 0x1FFF, .card_number = 1};
    assert(wiegand_card_valid(&smartpass));
    smartpass.facility_code++;
    assert(!wiegand_card_valid(&smartpass));
    wiegand_card_t actprox = {.format = ACTPHID, .oem = 900, .card_number = 1};
    assert(wiegand_card_valid(&actprox));
    actprox.issue_level = 1;
    assert(!wiegand_card_valid(&actprox));
    reset();
    assert(lf_t55xx_command(zero_id, sizeof(zero_id), output, &length) == STATUS_NOT_IMPLEMENTED);
    assert(writes == 0);

    /* --- Password opt-in --------------------------------------------------- */

    /* Nothing known and no matching factory key: the tag stays closed. */
    fresh();
    protect(0x12345678);
    assert(lf_t55xx_command(request, 16, output, &length) == STATUS_LF_TAG_LOGIN_REQUIRED);
    assert(!unlocked);

    /* The blank key is the last factory candidate. */
    fresh();
    protect(0x00000000);
    assert(lf_t55xx_command(request, 16, output, &length) == STATUS_LF_TAG_OK);
    memcpy(request + 16, output + 65, 4);
    request[1] = 2;
    assert(lf_t55xx_command(request, 20, output, &length) == STATUS_LF_TAG_OK);
    assert(memory[7] == 0);

    /* A supplied old key opens the tag, and flag 0x01 leaves block 7 blank. */
    fresh();
    protect(0x12345678);
    request[15] = 1;
    memcpy(request + 16, (uint8_t[]){0x12, 0x34, 0x56, 0x78}, 4);
    assert(lf_t55xx_command(request, 20, output, &length) == STATUS_LF_TAG_OK);
    memcpy(request + 20, output + 65, 4);
    request[1] = 2;
    assert(lf_t55xx_command(request, 24, output, &length) == STATUS_LF_TAG_OK);
    assert(memory[7] == 0 && (memory[0] & T5577_PWD) == 0);
    assert(output[3] == 2);
    /* Login frame, block 7, login frame with the new key, block 0. */
    assert(order[writes - 4] == 9 && order[writes - 3] == 7);
    assert(order[writes - 2] == 9 && order[writes - 1] == 0);

    /* The factory key is tried when the caller supplies nothing. */
    fresh();
    protect(0x20206666);
    assert(lf_t55xx_command(request, 16, output, &length) == STATUS_LF_TAG_OK);
    memcpy(request + 16, output + 65, 4);
    request[1] = 2;
    assert(lf_t55xx_command(request, 20, output, &length) == STATUS_LF_TAG_OK);
    assert(memory[7] == 0);

    /* Flag 0x02 sets the supplied new key and leaves the tag protected. */
    fresh();
    protect(0x12345678);
    request[2] = 2;
    request[15] = 1;
    memcpy(request + 16, (uint8_t[]){0x12, 0x34, 0x56, 0x78}, 4);
    memcpy(request + 20, (uint8_t[]){0xde, 0xad, 0xbe, 0xef}, 4);
    assert(lf_t55xx_command(request, 24, output, &length) == STATUS_LF_TAG_OK);
    memcpy(request + 24, output + 65, 4);
    request[1] = 2;
    assert(lf_t55xx_command(request, 28, output, &length) == STATUS_LF_TAG_OK);
    assert(memory[7] == 0xdeadbeef && (memory[0] & T5577_PWD) != 0);
    assert(output[3] == 2 && locked);
    /* The new key opens the tag afterwards. */
    locked = true;
    unlocked = false;
    t55xx_radio_password(0xdeadbeef);
    assert(unlocked);

    /* An unprotected tag takes the same flags without a login. */
    reset();
    request[1] = 1;
    request[2] = 2;
    request[15] = 0;
    memcpy(request + 16, (uint8_t[]){0x01, 0x02, 0x03, 0x04}, 4);
    assert(lf_t55xx_command(request, 20, output, &length) == STATUS_LF_TAG_OK);
    memcpy(request + 20, output + 65, 4);
    request[1] = 2;
    assert(lf_t55xx_command(request, 24, output, &length) == STATUS_LF_TAG_OK);
    assert(memory[7] == 0x01020304 && (memory[0] & T5577_PWD) != 0);
    request[2] = 1;
    request[15] = 0;

    (void)protect;
    /* A scan opens a protected tag only when the switch asked for it. */
    fresh();
    protect(0x20206666);
    uint8_t scan[7] = {2, 0, 0, 0, 0, 0, 0};
    assert(lf_t55xx_command(scan, 7, output, &length) == STATUS_LF_TAG_OK);
    assert(output[1] == 0);
    scan[2] = LF_T55XX_FLAG_SET_PASSWORD;
    assert(lf_t55xx_command(scan, 7, output, &length) == STATUS_LF_TAG_OK);
    assert(output[1] == 1 && (output[2] & 7) == 7);

    /* Operation 5 clears the page-1 lock word. */
    uint8_t unlock[7] = {2, 5, 0, 0, 0, 0, 0};
    assert(lf_t55xx_command(unlock, 7, output, &length) == STATUS_LF_TAG_OK);
    assert(length == 0);

    /* Operation 4 reports the page-1 lock word. */
    lock_bits = 0x0000ff00;
    uint8_t locks[7] = {2, 4, 0, 0, 0, 0, 0};
    assert(lf_t55xx_command(locks, 7, output, &length) == STATUS_LF_TAG_OK);
    assert(length == 8 && bytes_to_num(output, 4) == 0x0000ff00);

    /* Operation 3 reports the radio counters instead of a snapshot. */
    uint8_t probe[7] = {2, 3, 0, 0, 0, 0, 0};
    assert(lf_t55xx_command(probe, 7, output, &length) == STATUS_LF_TAG_OK);
    assert(length == 32);
    return 0;
}
