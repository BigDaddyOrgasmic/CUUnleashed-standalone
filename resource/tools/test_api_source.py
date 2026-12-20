from pathlib import Path
import unittest

from native_test import run_c, function

ROOT = Path(__file__).resolve().parents[2]
CONTROL = ROOT / 'firmware/application/src/services/control.c'


class ApiSource(unittest.TestCase):
    def test_usb_source_is_supported(self):
        application = ROOT / 'firmware/application/src'
        body = function(CONTROL.read_text(), 'api_source_supported')
        run_c(f'#include <stdbool.h>\n#include "{application}/services/control.h"\n{body}\n' +
              (ROOT / 'resource/tools/tests/api_source.c').read_text(),
              includes=[application])


if __name__ == '__main__':
    unittest.main()
