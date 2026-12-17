import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib import error

import p5s_inputs as mod


class Response(io.BytesIO):
    status = 200

    def __init__(self, value, url, headers=None):
        super().__init__(value)
        self.url = url
        self.headers = headers or {}

    def geturl(self):
        return self.url


class TestInputs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.payload = b'fixture (not real game data)'
        self.spec = mod.Spec('sample.dat', len(self.payload), hashlib.sha256(self.payload).hexdigest(),
                             'https://raw.githubusercontent.com/test/path/' + mod.COMMIT + '/sample.dat')
        mapping = patch.dict(mod.SPECS, sample=self.spec)
        mapping.start()
        self.addCleanup(mapping.stop)

    def fake(self, data=None, url=None, headers=None):
        return Response(self.payload if data is None else data, url or self.spec.url, headers)

    def test_pins_cannot_be_chosen_by_caller(self):
        for name in ('loader_dll', 'loader_asi', 'loader_ini', 'clean_bin', 'clean_idx'):
            spec = mod.SPECS[name]
            self.assertTrue(spec.url.startswith(mod._RAW))
            self.assertEqual(len(bytes.fromhex(spec.sha256)), 32)
            self.assertEqual(Path(spec.filename).name, spec.filename)
        with self.assertRaises(mod.InputError):
            mod.cache_fetch('https://elsewhere.invalid/file.dat', self.directory)

    def test_verified_download_then_reuse_offline(self):
        with patch.object(mod, '_open', return_value=self.fake()) as fetch:
            dest = mod.cache_fetch('sample', self.directory/'nested')
            self.assertEqual(dest.read_bytes(), self.payload)
            self.assertTrue(mod.validate('sample', dest))
            self.assertEqual(mod.cache_fetch('sample', dest.parent), dest)
            fetch.assert_called_once()
        self.assertEqual(list(dest.parent.iterdir()), [dest])

    def test_existing_unverified_cache_is_not_removed_or_replaced(self):
        dest = self.directory / self.spec.filename
        dest.write_bytes(b'other')
        with patch.object(mod, '_open') as fetch, self.assertRaises(mod.InputError):
            mod.cache_fetch('sample', self.directory)
        fetch.assert_not_called()
        self.assertEqual(dest.read_bytes(), b'other')

    def test_short_long_wrong_header_redirect_wrong_hash_or_truncation(self):
        cases = [self.fake(data=b'a'), self.fake(data=self.payload+b'!'),
                 self.fake(data=b'!'*len(self.payload)), self.fake(headers={'Content-Length':'90000'}),
                 self.fake(headers={'Content-Encoding':'br'}), self.fake(url='https://test.invalid/')]
        for case in cases:
            with self.subTest(case=case), patch.object(mod, '_open', return_value=case), self.assertRaises(mod.InputError):
                mod.cache_fetch('sample', self.directory)
            self.assertFalse(list(self.directory.iterdir()))

    def test_no_disk_and_network_leave_no_partial_cache(self):
        from types import SimpleNamespace
        with patch.object(mod.shutil, 'disk_usage', return_value=SimpleNamespace(free=0)), patch.object(mod, '_open') as fetch:
            with self.assertRaisesRegex(mod.InputError, 'места'):
                mod.cache_fetch('sample', self.directory)
            fetch.assert_not_called()
        with patch.object(mod, '_open', side_effect=error.URLError('fake')):
            with self.assertRaisesRegex(mod.InputError, 'HTTPS'):
                mod.cache_fetch('sample', self.directory)
        self.assertFalse(list(self.directory.iterdir()))

    def test_symlink_cache_not_followed(self):
        real = self.directory/'real'
        real.mkdir()
        link = self.directory/'link'
        try:
            link.symlink_to(real, target_is_directory=True)
        except OSError:
            self.skipTest('Permission to create symlinks unavailable')
        with patch.object(mod, '_open') as fetch, self.assertRaises(mod.InputError):
            mod.cache_fetch('sample', link)
        fetch.assert_not_called()
        self.assertFalse(list(real.iterdir()))

    def test_redirect_handler_does_not_follow(self):
        with self.assertRaises(mod.InputError):
            mod._Direct().redirect_request(None, None, 301, 'Move', {}, 'https://other.invalid/file')
