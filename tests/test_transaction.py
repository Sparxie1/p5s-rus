"""Synthetic filesystem tests, no P5S resources or installed game required."""
import contextlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import p5s_transaction as tx


class TransactionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.game = self.root/'Steam библиотека'/'P5S'
        self.game.mkdir(parents=True)
        (self.game/'game.exe').write_bytes(b'GAME')
        self.src = {}
        for i,k in enumerate(tx.ALLOWED):
            p = self.root/str(i)
            p.write_bytes(f'fixture {i}'.encode())
            self.src[k]=p
        self.saves = self.game/'unrelated.sav'
        self.saves.write_bytes(b'USER SAVE')

    def set_file(self, rel, data):
        p = self.game/rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def test_roundtrip_reuse_and_repeat(self):
        key = tx.LOADERS[0]
        reuse = self.set_file(key,self.src[key].read_bytes())
        self.assertFalse(tx.has_state(self.game))
        self.assertEqual(tx.plan(self.game,self.src)[key],'reuse')
        self.assertFalse((self.game/tx.STATE).exists())
        statuses=tx.apply(self.game,self.src)
        self.assertTrue(tx.has_state(self.game))
        self.assertEqual(statuses[key],'reuse')
        self.assertEqual(set(tx.verify(self.game).values()), {'ok'})
        self.assertEqual(tx.apply(self.game,self.src)[tx.OVERLAY[0]], 'owned')
        self.assertEqual(set(tx.uninstall(self.game)),set(self.src)-{key})
        self.assertEqual(reuse.read_bytes(), self.src[key].read_bytes())
        self.assertEqual(self.saves.read_bytes(), b'USER SAVE')
        self.assertFalse(tx.has_state(self.game))
        self.assertEqual(tx.uninstall(self.game),[])
        self.assertEqual(tx.apply(self.game,self.src),statuses)

    def test_conflict_prevents_partial_write_and_preserves_foreign_file(self):
        key = tx.OVERLAY[-1]
        foreign=self.set_file(key,b'OTHER MOD')
        with self.assertRaisesRegex(tx.TransactionError,'Конфликт'):
            tx.apply(self.game,self.src)
        self.assertEqual(foreign.read_bytes(), b'OTHER MOD')
        self.assertFalse((self.game/tx.OVERLAY[0]).exists())

    def test_changed_owned_file_refuses_uninstall_until_moved(self):
        tx.apply(self.game,self.src)
        edit = self.game/tx.OVERLAY[-1]
        edit.write_bytes(b'user edit')
        self.assertEqual(tx.verify(self.game)[tx.OVERLAY[-1]], 'changed')
        with self.assertRaisesRegex(tx.TransactionError,'изменён файл'):
            tx.uninstall(self.game)
        self.assertEqual(edit.read_bytes(), b'user edit')
        self.assertTrue((self.game/tx.OVERLAY[0]).is_file())
        edit.replace(self.root/'retained')
        tx.uninstall(self.game)
        self.assertEqual((self.root/'retained').read_bytes(),b'user edit')

    def test_external_replacement_is_not_removed_even_with_identical_bytes(self):
        tx.apply(self.game,self.src)
        rel=tx.OVERLAY[0]
        replica=self.root/'replica'; replica.write_bytes(self.src[rel].read_bytes())
        replica.replace(self.game/rel)
        tx.uninstall(self.game)
        self.assertTrue((self.game/rel).is_file())

    def test_failed_install_rolls_back_without_overwriting_race(self):
        external = tx.OVERLAY[1]
        saved = os.link
        def collision(src,dst):
            if dst == self.game/external:
                Path(dst).write_bytes(b'foreign')
            saved(src,dst)
        with patch.object(tx.os,'link',side_effect=collision):
            with self.assertRaisesRegex(tx.TransactionError,'чужой'):
                tx.apply(self.game,self.src)
        self.assertEqual((self.game/external).read_bytes(), b'foreign')
        self.assertFalse((self.game/tx.OVERLAY[0]).exists())
        self.assertFalse(tx.has_state(self.game))

    def test_interrupt_and_recovery(self):
        # A non-Exception interrupts the process between individual commits.
        saved=os.link
        count=0
        def stop(src,dst):
            nonlocal count
            saved(src,dst); count+=1
            if count == 2:
                raise KeyboardInterrupt
        with patch.object(tx.os,'link',side_effect=stop):
            with self.assertRaises(KeyboardInterrupt):
                tx.apply(self.game,self.src)
        self.assertFalse(tx.has_state(self.game))
        with self.assertRaisesRegex(tx.TransactionError, 'не завершилась'):
            tx.plan(self.game,self.src)
        self.assertEqual(set(tx.recover(self.game)),set(tx.OVERLAY[:2]))
        self.assertEqual(tx.recover(self.game),[])
        self.assertFalse((self.game/tx.OVERLAY[0]).exists())
        self.assertEqual(self.saves.read_bytes(), b'USER SAVE')

    def test_missing_installed_detected(self):
        tx.apply(self.game,self.src)
        (self.game/tx.OVERLAY[0]).unlink()
        self.assertEqual(tx.verify(self.game)[tx.OVERLAY[0]], 'missing')
        self.assertNotIn(tx.OVERLAY[0],tx.uninstall(self.game))

    def test_symlink_component_refused(self):
        outside=self.root/'outside';outside.mkdir()
        try: (self.game/'update').symlink_to(outside, target_is_directory=True)
        except OSError as e: self.skipTest(f'Symlink unavailable: {e}')
        with self.assertRaisesRegex(tx.TransactionError,'ссылка'):
            tx.apply(self.game,self.src)
        self.assertEqual(list(outside.iterdir()),[])

    def test_unknown_journal_not_adopted(self):
        folder=self.game/tx.STATE;folder.mkdir();f=folder/'my-notes';f.write_bytes(b'keep')
        with self.assertRaisesRegex(tx.TransactionError,'не распознана'):
            tx.apply(self.game,self.src)
        self.assertEqual(f.read_bytes(), b'keep')

    def test_invalid_key_or_missing_set_never_writes(self):
        with self.assertRaises(tx.TransactionError):tx.plan(self.game,{**self.src,'../a':self.src[tx.OVERLAY[0]]})
        with self.assertRaises(tx.TransactionError):tx.plan(self.game,{})
        self.assertFalse((self.game/tx.STATE).exists())

    def test_malformed_manifest_never_deletes(self):
        tx.apply(self.game,self.src)
        p=self.game/tx.STATE/'state.json'
        data=json.loads(p.read_bytes()); data['generation']='../../outside';p.write_text(json.dumps(data))
        with self.assertRaisesRegex(tx.TransactionError,'журнал'):
            tx.uninstall(self.game)
        self.assertTrue((self.game/tx.OVERLAY[0]).exists())
        self.assertEqual(self.saves.read_bytes(), b'USER SAVE')

    def test_concurrent_instances_refused(self):
        tx.apply(self.game,self.src)
        with tx._locked(self.game):
            with self.assertRaisesRegex(tx.TransactionError,'Другой экземпляр'):
                tx.uninstall(self.game)
        self.assertTrue(tx.has_state(self.game))

    def test_unmanaged_equal_overlay_is_never_claimed(self):
        for k in tx.OVERLAY:self.set_file(k,self.src[k].read_bytes())
        tx.apply(self.game,self.src)
        snapshot=self.game/tx.STATE
        gen=json.loads((snapshot/'state.json').read_bytes())['generation']
        self.assertFalse((self.game/tx.OVERLAY[0]).samefile(snapshot/gen/'file-0'))
        self.assertEqual(set(tx.uninstall(self.game)),set(tx.LOADERS))
        self.assertTrue(all((self.game/k).is_file() for k in tx.OVERLAY))

if __name__ == '__main__':
    unittest.main()
