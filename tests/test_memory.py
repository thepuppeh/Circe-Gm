# SPDX-License-Identifier: AGPL-3.0-only
import os
import sys
import time
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"Python"))
from campaign_memory import CampaignMemory
import circe_art

class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.mem=CampaignMemory(self.root/"db",self.root/"Vault"/"Player",self.root/"Vault"/"GM")
        with self.mem.connect() as db:
            for name,cat in [('Steve','npc'),('Lyra','npc'),('Absalom','location'),('Black Lantern','location')]:
                eid=db.execute('INSERT INTO entities(campaign,category,name,updated) VALUES(?,?,?,?)',('world',cat,name,1)).lastrowid
                db.execute("INSERT INTO facts(entity_id,key,value,turn_id,scope) VALUES(?,?,?,?,?)",(eid,'appearance',name+' appearance',1,'stable'))
                if name=='Steve': db.execute('INSERT INTO aliases VALUES(?,?)',(eid,'Steven'))
            db.execute("INSERT INTO turns(campaign,player,gm,event,private_hook,processed) VALUES(?,?,?,?,?,1)",('world','I meet Steve','Steve helps you','Steve lent a horse','secret hook'))
            for _ in range(4):
                db.execute("INSERT INTO turns(campaign,player,gm,event,processed) VALUES(?,?,?,?,1)",('world','I enter the Black Lantern','Lyra smiles at you in the Black Lantern','We talk in the tavern'))
    def tearDown(self):
        self.mem.worker.shutdown(wait=True)
        self.temp.cleanup()
    def test_scoped_retrieval(self):
        (self.mem.player/'Manual.md').write_text('Steve secret Obsidian-only content')
        with patch.object(Path,'rglob',side_effect=AssertionError('vault must not be scanned')):
            pub,priv,_=self.mem.context('world','I look around')
            self.assertEqual({e['name'] for e in pub['established_entities']},{'Lyra','Black Lantern'})
            self.assertEqual(pub['recent_events'],[])
            pub,_,_=self.mem.context('world','I miss Steve')
            self.assertIn('Steve',{e['name'] for e in pub['established_entities']})
            self.assertEqual(pub['recent_events'],['Steve lent a horse'])
            self.assertNotIn('secret',str(pub).lower())
            self.assertIn('Steve lent a horse',self.mem.command('world','(Recall Steven)'))
        self.assertNotIn('Steve',str(self.mem.context('other','I miss Steve')[0]))
    def test_export_incremental(self):
        self.mem.export('world')
        note=self.mem.player/'Characters'/'world'/'Steve.md'
        before=note.stat().st_mtime_ns
        self.mem.export('world')
        self.assertEqual(before,note.stat().st_mtime_ns)
        with self.mem.connect() as db:
            eid=db.execute("SELECT id FROM entities WHERE name='Lyra'").fetchone()[0]
            db.execute("INSERT INTO facts(entity_id,key,value,turn_id,scope) VALUES(?,?,?,?,?)",(eid,'ancestry','elf',2,'stable'))
        self.mem.export('world')
        self.assertEqual(before,note.stat().st_mtime_ns)
        self.assertIn('elf',(note.with_name('Lyra.md')).read_text())
        self.mem.command('world','(rename npc Steve to Steven)')
        self.assertTrue(note.with_name('Steven.md').exists())
        self.assertFalse(note.exists())
        self.assertIn('Steve',note.with_name('Steven.md').read_text())
    def test_backup(self):
        second=CampaignMemory(self.mem.base,self.mem.player,self.mem.gm)
        second.worker.shutdown()
        paths=list((self.mem.base/'backups').glob('*.sqlite3'))
        self.assertEqual(len(paths),1)
        import sqlite3
        with sqlite3.connect(paths[0]) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM turns').fetchone()[0],5)
    def test_large_history(self):
        with self.mem.connect() as db:
            db.executemany("INSERT INTO turns(campaign,player,gm,event,processed) VALUES(?,?,?,?,1)",[('world','I walk','The street is quiet','Walking')]*10000)
        start=time.perf_counter()
        pub,_,_=self.mem.context('world','I miss Steve')
        took=time.perf_counter()-start
        self.assertEqual(pub['recent_events'],['Steve lent a horse'])
        print(f'10,005 transcript retrieval: {took*1000:.1f} ms (synthetic, no model)')
        self.assertLess(took,5.0)
if __name__=='__main__': unittest.main()
