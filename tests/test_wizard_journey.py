"""Public-entry player journeys: real process + filesystem, no network/Steam."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import p5s_transaction as txn
from p5s_steam import BUILD, MANIFEST


HERE = Path(__file__).resolve().parents[1]
WIZARD = HERE / 'wizard.py'
RELEASE_DATA = (HERE / 'p5s-text-changes.zip').is_file() and (HERE / 'font-recipe-v1.json').is_file()


def tree(path):
    return {p.relative_to(path).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in path.rglob('*') if p.is_file()}


class WizardJourney(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.game = self.root / 'Steam библиотека' / 'steamapps' / 'common' / 'P5S'
        self.game.mkdir(parents=True)
        (self.game / 'game.exe').write_bytes(b'SYNTHETIC marker: not executable')
        self.original = self.game / 'data' / 'pd_ww' / 'LINKDATA.BIN'
        self.original.parent.mkdir(parents=True)
        self.original.write_bytes(b'Original game sentinel')
        self.save = self.game / 'foreign-user-save.sav'
        self.save.write_bytes(b'User save sentinel')
        self.mod = self.game / 'update' / 'foreign-mod'
        self.mod.parent.mkdir()
        self.mod.write_bytes(b'Other mod sentinel')
        self.stock_rdb = self.game / 'data' / 'motor_rsc' / 'RRPreview.rdb'
        self.stock_rdb.parent.mkdir()
        self.stock_rdb.write_bytes(b'Not read before preflight/consent.')
        self.local = self.root / 'empty local inputs'
        self.local.mkdir()
        self.manifest = self.game.parent.parent / MANIFEST
        self.set_build(BUILD)

    def set_build(self, value):
        self.manifest.write_text('"AppState"\n{\n"appid" "1382330"\n"installdir" "P5S"\n'
                                 f'"buildid" "{value}"\n}}\n', encoding='utf-8')

    def invoke(self, *args, reply=''):
        # Isolate all implicit caches from both the maintainer's and player's profile.
        env = dict(os.environ, HOME=str(self.root), LOCALAPPDATA=str(self.root / 'LocalAppData'))
        p = subprocess.run([sys.executable, '-I','-S','-B','-X','utf8',str(WIZARD), *map(str,args)],
                           cwd=self.root, input=reply, capture_output=True, encoding='utf-8',
                           timeout=40, env=env)
        self.assertNotIn('Traceback (most recent call last)', p.stderr + p.stdout)
        return p.returncode, p.stdout + p.stderr

    def fake_managed(self):
        src = {}
        for i, key in enumerate(txn.OVERLAY):
            file = self.root / f'fixture-{i}'
            file.write_bytes(f'Synthetic overlay member {i}'.encode('ascii'))
            src[key] = file
        txn.apply(self.game, src)

    def test_help_via_isolated_entrypoint(self):
        code, out = self.invoke('--help')
        self.assertEqual(code,0,out)
        for option in ('--game','--offline','--action','--check-package'):
            self.assertIn(option,out)

    def test_partial_extraction_gives_an_actionable_message(self):
        partial = self.root / 'Неполная распаковка'
        partial.mkdir()
        standalone = partial / 'wizard.py'
        standalone.write_bytes(WIZARD.read_bytes())
        p = subprocess.run([sys.executable,'-I','-S','-B','-X','utf8',str(standalone),'--help'],
                           input='', capture_output=True, encoding='utf-8', timeout=10)
        self.assertNotEqual(p.returncode,0)
        self.assertNotIn('Traceback',p.stdout + p.stderr)
        self.assertRegex((p.stdout + p.stderr).lower(),'распак|извлек')

    def test_interactive_menu_corrects_typo_and_quits_without_changes(self):
        before = tree(self.game)
        code, out = self.invoke(reply='ошибка\nq\n')
        self.assertNotEqual(code,2,out)
        self.assertIn('номер',out.lower())
        self.assertIn('отмен',out.lower())
        self.assertEqual(tree(self.game),before)

    def test_wrong_game_path(self):
        before = tree(self.game)
        code, out = self.invoke('--action','install','--game',self.game / 'update','--offline')
        self.assertEqual(code,2,out)
        self.assertIn('[ПАПКА]',out)
        self.assertEqual(tree(self.game),before)

    @unittest.skipUnless(RELEASE_DATA,'Run on the actual release bundle to check data preflight')
    def test_wrong_build_refuses_install_without_mod_or_cache_writes(self):
        self.set_build('9999')
        before = tree(self.game)
        code, out = self.invoke('--action','install','--game',self.game,'--offline')
        self.assertEqual(code,2,out)
        self.assertIn('[СБОРКА]',out)
        self.assertEqual(tree(self.game),before)

    @unittest.skipUnless(RELEASE_DATA,'Run on the actual release bundle to check data preflight')
    def test_offline_quit_at_missing_inputs_preserves_everything(self):
        before = tree(self.game)
        code, out = self.invoke('--action','install','--game',self.game,'--offline','--inputs',self.local,reply='q\n')
        self.assertNotEqual(code,2,out)
        self.assertIn('LINKDATA',out)
        self.assertNotIn('Скачать с указанного источника',out)
        self.assertEqual(tree(self.game),before)
        self.assertEqual(list(self.local.iterdir()),[])

    def test_new_build_may_verify_and_remove_without_touching_saves_or_other_mods(self):
        self.fake_managed()
        self.manifest.unlink()
        code, out = self.invoke('--game',self.game,'--action','verify','--offline')
        self.assertEqual(code,0,out)
        self.assertIn('совпада',out.lower())
        before = tree(self.game)
        code, out = self.invoke('--game',self.game,'--action','uninstall',reply='нет\n')
        self.assertNotEqual(code,2,out)
        self.assertEqual(tree(self.game),before)
        code, out = self.invoke('--game',self.game,'--action','uninstall',reply='да\n')
        self.assertEqual(code,0,out)
        for key in txn.OVERLAY:
            self.assertFalse((self.game / key).exists(),key)
        self.assertEqual(self.original.read_bytes(),b'Original game sentinel')
        self.assertEqual(self.save.read_bytes(),b'User save sentinel')
        self.assertEqual(self.mod.read_bytes(),b'Other mod sentinel')

    def test_changed_managed_file_refuses_removal_and_reports_corruption(self):
        self.fake_managed()
        (self.game / txn.OVERLAY[-1]).write_bytes(b'Player manual edit')
        before = tree(self.game)
        code, out = self.invoke('--game',self.game,'--action','verify')
        self.assertEqual(code,2,out)
        self.assertIn('[ПРОВЕРКА]',out)
        code, out = self.invoke('--game',self.game,'--action','uninstall',reply='да\n')
        self.assertEqual(code,2,out)
        self.assertIn('измен',out.lower())
        self.assertEqual(tree(self.game),before)


if __name__ == '__main__':
    unittest.main()
