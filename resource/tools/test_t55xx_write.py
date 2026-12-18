"""Host checks for the 3033 T55xx programming command, including passwords."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_lf_protocols import LF, ROOT, host_stubs


class T55xxWrite(unittest.TestCase):
    def test_programming_failure_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            host_stubs(directory)
            reader = ROOT / 'firmware/application/src/rfid/reader/lf'
            binary = directory / 't55xx'
            sources = [ROOT / 'resource/tools/tests/t55xx_program.c', reader / 'lf_t55xx.c',
                       LF.parent.parent / 'hex_utils.c', LF.parent.parent / 'parity.c']
            sources += [LF / ('protocols/' + name + '.c') for name in
                        ['em410x', 'hidprox', 'wiegand', 'ioprox', 'pac', 'viking', 'jablotron', 'idteck']]
            sources += list((LF / 'utils').glob('*.c'))
            subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', '-Wno-unused-function',
                            '-fsanitize=address,undefined', '-I', str(directory), '-I', str(LF),
                            '-I', str(LF / 'protocols'), '-I', str(LF / 'utils'),
                            '-I', str(LF.parent), '-I', str(LF.parent.parent),
                            '-I', str(reader), '-I', str(ROOT / 'firmware/application/src'),
                            *map(str, sources), '-lm', '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True, timeout=10)


if __name__ == '__main__':
    unittest.main()
