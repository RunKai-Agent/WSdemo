import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import backend.db.database as database

class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.dbpath = self.root / 'test.db'
        with closing(sqlite3.connect(self.dbpath)) as c:
            c.executescript('''
                CREATE TABLE cases(id TEXT PRIMARY KEY,name TEXT,created TEXT);
                CREATE TABLE files(id TEXT PRIMARY KEY,case_id TEXT,name TEXT,sha TEXT,content TEXT,kind TEXT);
                CREATE TABLE findings(id TEXT PRIMARY KEY,case_id TEXT,kind TEXT,title TEXT,detail TEXT,evidence TEXT,status TEXT);
                CREATE TABLE runs(id TEXT PRIMARY KEY,case_id TEXT,status TEXT,trace TEXT,created TEXT);
                INSERT INTO cases VALUES('c','case','now');
                INSERT INTO files VALUES('f','c','file','sha','[]','.txt');
                INSERT INTO findings VALUES('x','c','text','t','d','[]','已排除');
            ''')
            c.commit()
        self.patches = [patch.object(database,'DB_PATH',self.dbpath), patch.object(database,'DATA_DIR',self.root)]
        for p in self.patches: p.start()

    def tearDown(self):
        for p in self.patches: p.stop()
        self.temp.cleanup()

    def test_migration_is_idempotent_and_preserves_reviews(self):
        database.initialize(); database.initialize()
        with database.db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM schema_migrations').fetchone()[0], 2)
            self.assertEqual(c.execute("SELECT revision FROM case_revisions WHERE case_id='c'").fetchone()[0],1)
            c.execute("INSERT INTO files VALUES('f2','c','second','sha2','[]','.txt')")
            self.assertEqual(c.execute("SELECT revision FROM document_versions WHERE file_id='f2'").fetchone()[0],2)
            self.assertEqual(c.execute('SELECT role FROM document_metadata WHERE file_id=?',('f',)).fetchone()[0], 'unconfirmed')
            self.assertEqual(c.execute('SELECT count(*) FROM finding_history').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT new_status FROM review_history').fetchone()[0], '已排除')
            c.execute("UPDATE findings SET status='已确认' WHERE id='x'")
            c.execute("DELETE FROM findings WHERE id='x'")
            self.assertEqual(c.execute('SELECT status FROM finding_history ORDER BY event_id DESC').fetchone()[0], '已确认')
            self.assertEqual(c.execute('SELECT count(*) FROM review_history').fetchone()[0],2)
            self.assertEqual(c.execute('SELECT count(*) FROM files').fetchone()[0],2)

if __name__=='__main__': unittest.main()

class FindingPersistenceTests(MigrationTests):
    def test_rerun_preserves_identity_review_and_versions(self):
        from backend.db.findings import persist_findings
        database.initialize()
        evidence=[{'file_id':'f','location':'全文','excerpt':'示例文本'}]
        candidate={'kind':'text','title':'线索','detail':'说明','evidence':evidence}
        with database.db() as c:
            persist_findings(c,'c','run1',[candidate])
            row=c.execute("SELECT * FROM findings WHERE title='线索'").fetchone()
            fid=row['id']
            c.execute("UPDATE findings SET status='已确认' WHERE id=?",(fid,))
            persist_findings(c,'c','run2',[candidate])
            row=c.execute('SELECT * FROM findings WHERE id=?',(fid,)).fetchone()
            self.assertEqual(row['status'],'已确认')
            self.assertEqual(c.execute('SELECT count(*) FROM finding_versions WHERE finding_id=?',(fid,)).fetchone()[0],2)
            persist_findings(c,'c','run3',[])
            self.assertEqual(c.execute('SELECT active FROM finding_lifecycle WHERE finding_id=?',(fid,)).fetchone()[0],0)
            self.assertEqual(c.execute('SELECT count(*) FROM review_history WHERE finding_id=?',(fid,)).fetchone()[0],1)
