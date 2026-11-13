import sqlite3
import tempfile
from pathlib import Path
import unittest
from backend.s9 import checkpoints as cp

class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.conn=sqlite3.connect(':memory:')
        cp.install(self.conn)
    def tearDown(self): self.conn.close()
    def test_resume_after_lease_expiry_and_stale_worker_fenced(self):
        job=cp.create_job(self.conn,'case',3,'hash',[{'n':1},{'n':2}])
        first=cp.claim(self.conn,job,lease_seconds=10,now=100)
        cp.finish_batch(self.conn,job,first,0,{'value':1},3,now=101)
        second=cp.claim(self.conn,job,lease_seconds=10,now=111)
        self.assertNotEqual(first,second)
        with self.assertRaises(cp.LeaseLost): cp.finish_batch(self.conn,job,first,1,{'value':2},3,now=112)
        self.assertEqual(cp.next_batch(self.conn,job,second,now=112),(1,{'n':2}))
        cp.finish_batch(self.conn,job,second,1,{'value':2},3,now=113)
        self.assertEqual(self.conn.execute('SELECT status,completed_batches FROM s9_jobs').fetchone(),('completed',2))
    def test_replay_and_stale_revision(self):
        job=cp.create_job(self.conn,'case',4,'key',[1,2])
        token=cp.claim(self.conn,job,now=0)
        cp.finish_batch(self.conn,job,token,0,{'n':1},4,now=1)
        cp.finish_batch(self.conn,job,token,0,{'n':1},4,now=2)
        with self.assertRaises(ValueError): cp.finish_batch(self.conn,job,token,0,{'n':2},4,now=3)
        with self.assertRaises(cp.StaleRevision): cp.finish_batch(self.conn,job,token,1,{},5,now=4)
        self.assertEqual(self.conn.execute('SELECT completed_batches FROM s9_jobs').fetchone()[0],1)
    def test_checkpoint_survives_connection_reopen(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'queue.sqlite'
            conn=sqlite3.connect(path)
            cp.install(conn)
            job=cp.create_job(conn,'project',7,'data-version',[{'part':1},{'part':2}])
            old=cp.claim(conn,job,lease_seconds=10,now=100)
            cp.finish_batch(conn,job,old,0,{'answer':1},7,now=101)
            conn.close()
            conn=sqlite3.connect(path)
            new=cp.claim(conn,job,lease_seconds=10,now=111)
            self.assertEqual(cp.next_batch(conn,job,new,now=112),(1,{'part':2}))
            cp.finish_batch(conn,job,new,1,{'answer':2},7,now=113)
            self.assertEqual(conn.execute('SELECT status,completed_batches FROM s9_jobs').fetchone(),('completed',2))
            conn.close()

    def test_database_revision_checked_in_same_transaction(self):
        self.conn.execute('CREATE TABLE case_revisions(case_id TEXT PRIMARY KEY,revision INTEGER)')
        self.conn.execute("INSERT INTO case_revisions VALUES('case', 1)")
        self.conn.commit()
        job=cp.create_job(self.conn,'case',1,'key',[1])
        token=cp.claim(self.conn,job,now=0)
        self.conn.execute("UPDATE case_revisions SET revision=2 WHERE case_id='case'")
        self.conn.commit()
        with self.assertRaises(cp.StaleRevision): cp.finish_batch(self.conn,job,token,0,{},1,now=1)
        self.assertEqual(self.conn.execute('SELECT completed_batches FROM s9_jobs').fetchone()[0],0)

    def test_cancel_resume_and_one_active_per_case(self):
        job=cp.create_job(self.conn,'case',1,'key',[1])
        with self.assertRaises(sqlite3.IntegrityError): cp.create_job(self.conn,'case',1,'key',[1])
        token=cp.claim(self.conn,job,now=0)
        cp.cancel(self.conn,job)
        with self.assertRaises(cp.LeaseLost): cp.next_batch(self.conn,job,token,now=1)
        self.assertTrue(cp.resume(self.conn,job))
        self.assertIsNotNone(cp.claim(self.conn,job,now=2))
