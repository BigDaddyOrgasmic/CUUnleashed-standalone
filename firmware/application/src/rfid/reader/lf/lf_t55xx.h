#pragma once

#include <stddef.h>
#include <stdint.h>

/* Command 3033, version 2. All integers are big-endian.
 * Request: version, operation (0 inspect / 1 prepare / 2 program), flags, four
 * zero reserved bytes. Flag 0x01 leaves the tag without a password and blanks
 * block 7; flag 0x02 sets the supplied password. Prepare/program append
 * type:u16, EM clock:u8 (0/16/32/64), image length:u8, existing LF image bytes,
 * old-key count:u8 and that many u32 keys to unlock a protected tag, then the
 * new password:u32 when flag 0x02 is set; program appends fingerprint:u32.
 * Password, extended, AOR and OTP *configurations* are still not programmed,
 * but a protected tag is unlocked with the supplied or factory keys.
 * Snapshot: version, detected, readable mask, result (0 observed / 1 unchanged /
 * 2 programmed and verified), eight u32 words; password word 7 stays zero.
 * Plan: snapshot, word count:u8, seven desired u32 words, fingerprint:u32.
 * The fingerprint binds the configuration and words needed by this plan;
 * equal contents are indistinguishable. It is not a silicon UID. */
#define LF_T55XX_VERSION 2
#define LF_T55XX_SNAPSHOT_BYTES 36
#define LF_T55XX_PLAN_BYTES 69
#define LF_T55XX_FLAG_NO_PASSWORD 0x01u
#define LF_T55XX_FLAG_SET_PASSWORD 0x02u
#define LF_T55XX_MAX_KEYS 8

uint16_t lf_t55xx_command(const uint8_t *request, size_t size,
    uint8_t *output, uint16_t *length);
