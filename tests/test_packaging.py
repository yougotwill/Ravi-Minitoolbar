import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import package_oxt


class PackagingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='minitoolbar-package-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        assert self.root.is_relative_to(Path(tempfile.gettempdir()).resolve())
        self.src = self.root / 'extension'
        for name in ('META-INF/manifest.xml', 'description.xml', 'Addons.xcu', 'Commands.xcu',
                     'Jobs.xcu', 'ProtocolHandler.xcu', 'pythonpath/MiniToolbarService.py',
                     'pythonpath/MiniToolbarGeometry.py', 'pythonpath/MiniToolbarVisuals.py',
                     'pythonpath/MiniToolbarActions.py', 'pythonpath/MiniToolbarFonts.py',
                     'pythonpath/__pycache__/bad.pyc'):
            file = self.src / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text('test', encoding='utf-8')
        self.dest = self.root / 'MiniToolbar.oxt'

    def test_archive_contains_runtime_helpers_and_no_bytecode(self):
        package_oxt.package(self.src, self.dest)
        with zipfile.ZipFile(self.dest) as archive:
            self.assertIsNone(archive.testzip())
            self.assertIn('pythonpath/MiniToolbarGeometry.py', archive.namelist())
            self.assertTrue(all('\\' not in name and '__pycache__' not in name for name in archive.namelist()))

    def test_repo_only_notes_are_not_shipped(self):
        (self.src / 'NOTES.md').write_text('dev notes', encoding='utf-8')
        package_oxt.package(self.src, self.dest)
        with zipfile.ZipFile(self.dest) as archive:
            self.assertNotIn('NOTES.md', archive.namelist())
            self.assertIn('description.xml', archive.namelist())

    def test_build_creates_missing_output_folder(self):
        dest = self.root / 'build' / 'MiniToolbar.oxt'
        package_oxt.package(self.src, dest)
        self.assertTrue(dest.is_file())

    def _real_description(self, version='9.8.7'):
        (self.src / 'description.xml').write_text(
            '<desc:description xmlns:desc="http://openoffice.org/extensions/description/2006">'
            f'<desc:version value="{version}"/></desc:description>', encoding='utf-8')

    def test_release_publishes_versioned_build_to_site(self):
        self._real_description()
        site = self.root / 'site'
        site.mkdir()
        (site / 'index.html').write_text('Download MiniToolbar.oxt 9.8.7 now', encoding='utf-8')
        result = package_oxt.release(self.src, self.root / 'build', site)
        self.assertEqual(result['version'], '9.8.7')
        self.assertTrue((self.root / 'build' / 'MiniToolbar-9.8.7.oxt').is_file())
        self.assertEqual((site / 'MiniToolbar.oxt').read_bytes(),
                         (self.root / 'build' / 'MiniToolbar-9.8.7.oxt').read_bytes())
        self.assertEqual(result['warnings'], [])

    def test_release_warns_when_site_text_has_another_version(self):
        self._real_description('2.6.0')
        site = self.root / 'site'
        site.mkdir()
        (site / 'index.html').write_text('Download MiniToolbar.oxt 2.5.0 now', encoding='utf-8')
        result = package_oxt.release(self.src, self.root / 'build', site)
        self.assertEqual(len(result['warnings']), 1)

    def test_failed_release_keeps_previous_website_download(self):
        self._real_description()
        site = self.root / 'site'
        site.mkdir()
        (site / 'MiniToolbar.oxt').write_bytes(b'previous download')
        with patch.object(package_oxt.shutil, 'copyfile', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                package_oxt.release(self.src, self.root / 'build', site)
        self.assertEqual((site / 'MiniToolbar.oxt').read_bytes(), b'previous download')
        self.assertFalse(list(site.glob('*.tmp')))

    def test_failed_build_preserves_previous_package(self):
        self.dest.write_bytes(b'previous valid package')
        with patch.object(package_oxt, '_write_archive', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                package_oxt.package(self.src, self.dest)
        self.assertEqual(self.dest.read_bytes(), b'previous valid package')
        self.assertFalse(list(self.root.glob('*.oxt.tmp')))

    def test_invalid_source_preserves_previous_package(self):
        self.dest.write_bytes(b'previous valid package')
        with self.assertRaises(FileNotFoundError):
            package_oxt.package(self.root / 'missing', self.dest)
        self.assertEqual(self.dest.read_bytes(), b'previous valid package')

    def test_missing_geometry_preserves_previous_package(self):
        self.dest.write_bytes(b'previous valid package')
        (self.src / 'pythonpath/MiniToolbarGeometry.py').unlink()
        with self.assertRaises(FileNotFoundError):
            package_oxt.package(self.src, self.dest)
        self.assertEqual(self.dest.read_bytes(), b'previous valid package')

    def test_missing_actions_module_preserves_previous_package(self):
        self.dest.write_bytes(b'previous valid package')
        (self.src / 'pythonpath/MiniToolbarActions.py').unlink()
        with self.assertRaises(FileNotFoundError):
            package_oxt.package(self.src, self.dest)
        self.assertEqual(self.dest.read_bytes(), b'previous valid package')


if __name__ == '__main__':
    unittest.main()
