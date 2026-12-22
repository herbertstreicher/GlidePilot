"""Portable checks of the Windows distribution boundary, without a Windows runtime."""
import importlib.util
from pathlib import Path
import tempfile
import unittest


script=Path(__file__).resolve().parents[2]/'windows'/'package.py'
spec=importlib.util.spec_from_file_location('windows_packaging',script)
package=importlib.util.module_from_spec(spec)
spec.loader.exec_module(package)


class ArchivePrivacy(unittest.TestCase):
    def test_local_state_and_media(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ('project-memory.txt','project-read-only.txt','projects.sqlite3','recent-tasks.json','custom-instructions.txt','DETAILED-LOGS.TXT',
                         '.env.local','demo.MP4','session.jsonl','GlidePilot-audit-01.json',
                         'identity.P12','cache.sqlite-wal','key.pem'):
                with self.subTest(name=name),self.assertRaises(ValueError):
                    package.check_member(Path(folder)/name)
            for name in ('LICENSE','README.md','task_memory.py','silero_vad.onnx','python.exe'):
                package.check_member(Path(folder)/name)

    def test_stale_stage_or_private_dependency_stops_before_archive(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            stage=root/'stage'
            (stage/'python').mkdir(parents=True)
            (stage/'GlidePilot.exe').touch()
            files=root/'libs'
            files.mkdir()
            for unwanted in (stage/'stale.py',files/'RECENT-TASKS.JSON'):
                unwanted.touch()
                with self.assertRaises(ValueError):
                    package.bundle(root,files,files,files)
                self.assertFalse((stage/'app').exists())
                self.assertFalse(list(root.glob('*.zip')))
                unwanted.unlink()

    @unittest.skipUnless(hasattr(Path,'symlink_to'),'requires links')
    def test_link_in_dependency_tree(self):
        with tempfile.TemporaryDirectory() as folder:
            link=Path(folder)/'innocent.txt'
            try:link.symlink_to(Path(folder)/'missing.txt')
            except OSError:self.skipTest('symlink creation unavailable')
            with self.assertRaises(ValueError):package.check_member(link)
