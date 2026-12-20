from pathlib import Path
import unittest

from native_test import run_c

ROOT = Path(__file__).resolve().parents[2]
APPLICATION = ROOT / 'firmware/application/src'
HARNESS = (ROOT / 'resource/tools/tests/dev_commands.c').read_text()
INCLUDE = '#include "../../firmware/application/src/dev/dev_cmd.c"'


def build() -> str:
    source = (APPLICATION / 'dev/dev_cmd.c').read_text().split('#include "dev_cmd.h"', 1)[1]
    return HARNESS.replace(
        INCLUDE,
        f'#include "{APPLICATION}/dev/dev_cmd.h"\n#include "{APPLICATION}/data_cmd.h"\n' + source,
    )


class DevCommands(unittest.TestCase):
    def test_log_ring(self):
        run_c(build(), includes=[APPLICATION, APPLICATION / "utils", APPLICATION / "rfid/reader/hf"])


if __name__ == '__main__':
    unittest.main()
