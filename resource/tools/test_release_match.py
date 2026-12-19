"""The release gate compares the web archive both builds produced."""
from pathlib import Path
from zipfile import ZipFile
import tempfile
import unittest

from release_match import compare


def archive(directory, name, members):
    path = Path(directory) / name
    with ZipFile(path, 'w') as package:
        for member, data in members.items():
            package.writestr(member, data)
    return path


class ReleaseMatch(unittest.TestCase):
    def test_identical_content_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = archive(tmp, 'a.zip', {'app.mjs': b'one', 'releases/x.json': b'y'})
            second = archive(tmp, 'b.zip', {'releases/x.json': b'y', 'app.mjs': b'one'})
            self.assertEqual(compare(first, second), 1)

    def test_different_bytes_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = archive(tmp, 'a.zip', {'app.mjs': b'one'})
            second = archive(tmp, 'b.zip', {'app.mjs': b'two'})
            with self.assertRaisesRegex(ValueError, 'app.mjs'):
                compare(first, second)

    def test_extra_member_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = archive(tmp, 'a.zip', {'app.mjs': b'one'})
            second = archive(tmp, 'b.zip', {'app.mjs': b'one', 'dev/app.mjs': b'one'})
            with self.assertRaisesRegex(ValueError, 'dev/app.mjs'):
                compare(first, second)

    def test_release_manifests_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = archive(tmp, 'a.zip', {'app.mjs': b'one', 'releases/local.json': b'x'})
            second = archive(tmp, 'b.zip', {'app.mjs': b'one', 'releases/ci.json': b'y'})
            self.assertEqual(compare(first, second), 1)

    def test_firmware_update_packages_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = archive(tmp, 'a.zip', {'app.mjs': b'one', 'updates/x.zip': b'firmware'})
            second = archive(tmp, 'b.zip', {'app.mjs': b'one'})
            self.assertEqual(compare(first, second), 1)

    def test_an_unreadable_archive_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = archive(tmp, 'a.zip', {'app.mjs': b'one'})
            broken = Path(tmp) / 'b.zip'
            broken.write_bytes(b'not a zip')
            with self.assertRaisesRegex(ValueError, 'archive'):
                compare(first, broken)


if __name__ == '__main__':
    unittest.main()
