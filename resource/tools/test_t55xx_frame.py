"""Host checks for the T55xx radio frame: layout and the capture handshake.

The command harness stubs ``t55xx_radio_*`` out entirely, so a frame that never
arms the ADC capture passed every test while the field stayed silent.
"""
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_lf_protocols import ROOT, host_stubs


class T55xxRadioFrame(unittest.TestCase):
    def test_read_frames_carry_the_key_and_arm_the_capture(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            host_stubs(directory)
            (directory / 'bsp_delay.h').write_text(
                '#include <stdint.h>\nvoid bsp_delay_ms(uint16_t);\nvoid bsp_delay_us(uint32_t);\n')
            (directory / 'bsp_wdt.h').write_text('void bsp_wdt_feed(void);\n')
            (directory / 'bsp_time.h').write_text('''#pragma once
#include <stdint.h>
typedef struct { volatile uint32_t time; } autotimer;
autotimer *bsp_obtain_timer(uint32_t initial);
void bsp_return_timer(autotimer *timer);
/* Advances per poll, so a missing capture ends the wait instead of hanging. */
#define NO_TIMEOUT_1MS(timer, limit) ((timer)->time++ <= (limit))
''')
            (directory / 'hw_connect.h').write_text('#define LF_ANT_DRIVER 20\n')
            (directory / 'nrf_gpio.h').write_text(
                '#include <stdint.h>\nvoid nrf_gpio_cfg_output(uint32_t);\n'
                'void nrf_gpio_pin_clear(uint32_t);\n')
            (directory / 'nrfx_pwm.h').write_text(
                '#include <stdbool.h>\n#include <stdint.h>\n'
                'typedef struct { uint32_t pin; } nrfx_pwm_t;\n'
                'void nrfx_pwm_stop(nrfx_pwm_t *, bool);\n')
            (directory / 'ble_main.h').write_text(
                '#include <stddef.h>\n#include <stdint.h>\n'
                'typedef int16_t nrf_saadc_value_t;\n'
                'typedef void (*lf_adc_callback_t)(int16_t *, size_t);\n')
            (directory / 'timeslot.h').write_text(
                '#include <stdint.h>\ntypedef void (*timeslot_callback_t)(void);\n'
                'void request_timeslot(uint32_t, timeslot_callback_t);\n')
            (directory / 'nrfx_saadc.h').write_text(
                '#include <stdint.h>\ntypedef int16_t nrf_saadc_value_t;\n')
            reader = ROOT / 'firmware/application/src/rfid/reader/lf'
            protocols = ROOT / 'firmware/application/src/rfid/nfctag/lf'
            binary = directory / 't55xx_frame'
            subprocess.run([
                'cc', '-std=c11', '-Wall', '-Werror', '-Wno-unused-function',
                '-fsanitize=address,undefined',
                '-I', str(directory), '-I', str(protocols), '-I', str(reader),
                '-I', str(reader.parent), '-I', str(README_PARENT := ROOT / 'firmware/application/src'),
                str(ROOT / 'resource/tools/tests/t55xx_radio_frame.c'),
                str(reader / 't55xx_radio.c'),
                '-o', str(binary),
            ], check=True)
            subprocess.run([str(binary)], check=True, timeout=20)


if __name__ == '__main__':
    unittest.main()
