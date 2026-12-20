from pathlib import Path
import tempfile
import unittest

from native_test import run_c

ROOT = Path(__file__).resolve().parents[2]
APPLICATION = ROOT / 'firmware/application/src'

# The real ble_main.h pulls the SoftDevice headers; the transport surface the
# envelope touches is these three calls.
BLE_MAIN_STUB = '''\
#include <stdbool.h>
#include <stdint.h>
#define BLE_LINK_INFO_BYTES 24u
uint16_t ble_nus_payload_limit(void);
void ble_link_profile(uint8_t, uint8_t, uint8_t *);
bool ble_stream_response(uint8_t *, uint16_t);
'''


class BleApiSource(unittest.TestCase):
    def test_usb_request_reaches_the_service_and_events_go_back_to_usb(self):
        harness = (ROOT / 'resource/tools/tests/ble_api_source.c').read_text()
        source = (APPLICATION / 'net/ble_api.c').read_text().split('#include "ble_api.h"', 1)[1]
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / 'ble_main.h').write_text(BLE_MAIN_STUB)
            run_c(
                f'#include "{APPLICATION}/net/ble_api.h"\n' + harness.replace(
                    '#include "../../firmware/application/src/net/ble_api.c"',
                    source,
                ),
                includes=[directory, APPLICATION, APPLICATION / "utils", APPLICATION / "rfid/reader/hf"],
            )


if __name__ == '__main__':
    unittest.main()
