"""Validate standalone BLE packaging and its complete, content-checked shell."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from prepare_hosted_web import prepare, FILES
from hosted_web import bundle, archived_shell
from test_prepare_pages import resources, zipped


class HostedTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.site = self.root / 'input'
        self.site.mkdir()
        pages = {
            'index.html': '<!doctype html><head><script type="module" src="./native-bluetooth.mjs"></script>'
                          '<script type="module" src="./app.mjs"></script></head>',
            'update.html': '<!doctype html><head><script type="module" src="./native-bluetooth.mjs"></script>'
                           '<script type="module" src="./update.mjs"></script></head>',
        }
        for name in FILES:
            (self.site / name).write_bytes(pages.get(name, name).encode())
        self.cdn = self.root / 'resources.zip'
        cdn = resources('pinned modules')
        for asset in ('hardnested', 'tables'):
            prefix = asset + '/' + hashlib.sha256(asset.encode()).hexdigest() + '/'
            cdn[prefix + 'manifest.json'] = b'{"version":1}'
            cdn[prefix + 'module.wasm'] = asset.encode()
            cdn[prefix + 'LICENSE'] = b'license'
        for name in list(cdn):
            if name.endswith('/LICENSE'):
                base = name.rsplit('/', 1)[0]
                cdn[base + '/docs/licenses/NOTICE.md'] = b'notice'
                cdn[base + '/docs/licenses/mifare-dictionaries.txt'] = b'dictionary'
        manifest_path = next(name for name in cdn if name.startswith('releases/'))
        manifest = json.loads(cdn.pop(manifest_path))
        manifest['resources'] = [{'path': name, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
                                 for name, data in cdn.items() if not name.startswith('releases/')]
        data = json.dumps(manifest).encode()
        cdn['releases/' + hashlib.sha256(data).hexdigest() + '.json'] = data
        self.cdn.write_bytes(zipped(cdn))
        self.output = self.root / 'output'

    def test_complete_shell_manifest_and_isolated_resources(self):
        version = prepare(self.site, self.cdn, self.output)
        html = (self.output / 'app/index.html').read_text()
        self.assertIn(f'name="chameleon-shell" content="{version}"', html)
        self.assertIn('name="chameleon-resources" content="../"', html)
        worker = (self.output / 'app/sw.mjs').read_text()
        config = json.loads(worker.split(' = ', 1)[1].split(';\n', 1)[0])
        self.assertEqual(config['version'], version)
        self.assertEqual({entry['path'] for entry in config['files']}, set(FILES))
        for entry in config['files']:
            data = (self.output / 'app' / entry['path']).read_bytes()
            self.assertEqual(entry['size'], len(data))
            self.assertEqual(entry['sha256'], hashlib.sha256(data).hexdigest())
        self.assertNotIn('skipWaiting(', worker)
        self.assertTrue((self.output / 'app/update.html').exists())
        self.assertEqual({path.name for path in (self.output / 'app').iterdir()}, {*FILES, 'sw.mjs'})
        self.assertIn('src="./native-bluetooth.mjs"', (self.output / 'app/index.html').read_text())
        self.assertTrue((self.output / '.nojekyll').exists())
        self.assertTrue(any((self.output / 'core').rglob('*.wasm')))
        # GPL and dictionary notices must survive packaging under every asset.
        for asset in ('core', 'hardnested', 'tables'):
            self.assertTrue(any((self.output / asset).rglob('LICENSE')), asset)
            self.assertTrue(any((self.output / asset).rglob('docs/licenses/NOTICE.md')), asset)
            self.assertTrue(any((self.output / asset).rglob('docs/licenses/mifare-dictionaries.txt')), asset)

    def test_corrupt_resources_or_incomplete_shell_leave_no_output(self):
        for corrupt in (True, False):
            with self.subTest(corrupt=corrupt):
                if corrupt:
                    self.cdn.write_bytes(b'invalid ZIP')
                else:
                    self.cdn.write_bytes(zipped(resources('pinned modules')))
                    (self.site / 'worker.mjs').unlink()
                with self.assertRaises(Exception):
                    prepare(self.site, self.cdn, self.output)
                self.assertFalse(self.output.exists())

    def test_old_shells_remain_valid_and_new_updater_is_integrity_bound(self):
        from hosted_web import HOSTED_ONLY
        self.assertIn('native-bluetooth.mjs', HOSTED_ONLY)
        for dropped in (set(), {'ble-update.mjs'}, {'native-bluetooth.mjs'}, set(HOSTED_ONLY)):
            with self.subTest(dropped=sorted(dropped)):
                raw = {name: (self.site / name).read_bytes() for name in FILES if name not in dropped}
                version, files = bundle(raw)
                prefix = 'web/' + version + '/'
                resources = {prefix + name: data for name, data in files.items()}
                manifest = {'source': {'committedAt': 1}, 'webApp': {'version': version, 'path': prefix},
                    'resources': [{'path': name, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
                                  for name, data in resources.items()]}
                self.assertEqual(archived_shell(manifest, resources)[1], files)
                if not dropped:
                    resources[prefix + 'ble-update.mjs'] += b'corrupt'
                    with self.assertRaises(ValueError):
                        archived_shell(manifest, resources)

    def test_existing_package_cannot_be_overwritten(self):
        self.output.mkdir()
        marker = self.output / 'keep.txt'
        marker.write_bytes(b'existing complete package')
        with self.assertRaisesRegex(ValueError, 'must be empty'):
            prepare(self.site, self.cdn, self.output)
        self.assertEqual(marker.read_bytes(), b'existing complete package')


if __name__ == '__main__':
    unittest.main()
