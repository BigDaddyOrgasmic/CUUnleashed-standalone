#pragma once
#include "protocols/t55xx_decode.h"

bool t55xx_radio_detect(t55xx_demod_t *demod);
bool t55xx_radio_read(uint8_t block,
    const t55xx_demod_t *demod, uint32_t *word);
void t55xx_radio_write(uint8_t block, uint32_t word);
void t55xx_radio_write_page(uint8_t page, uint8_t block, uint32_t word);
void t55xx_radio_write_here(uint8_t block, uint32_t word);
void t55xx_radio_password(uint32_t password);
void t55xx_radio_begin(void);
void t55xx_radio_end(void);
void t55xx_radio_password_here(uint32_t word);
bool t55xx_radio_read_here(uint8_t block, const t55xx_demod_t *demod, uint32_t *word);
bool t55xx_radio_detect_here(t55xx_demod_t *demod);
bool t55xx_radio_read_auth(uint8_t block, uint32_t password, const t55xx_demod_t *demod, uint32_t *word);
bool t55xx_radio_detect_auth(uint32_t password, t55xx_demod_t *demod);
bool t55xx_radio_read_page(uint8_t page, uint8_t block, const t55xx_demod_t *demod,
    uint32_t *word);
/* Login and write in one frame; the key travels with the data. */
void t55xx_radio_write_auth(uint8_t block, uint32_t password, uint32_t word);
/* Counters for the bench: captured, short, detected, decoded, last sample
 * count, auth attempts, detect attempts, detect hits. */
void t55xx_radio_debug(uint32_t *out);
/* Bench aid: one capture as min/max plus a decimated raw slice. */
bool t55xx_radio_dump(uint8_t *out, uint16_t *length, size_t start, size_t stride);
