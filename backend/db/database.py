"""SQLite access and additive, repeatable migration from the prototype."""
import json
import sqlite3
from backend.config import DB_PATH, DATA_DIR


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc, traceback):
        try:
            return super().__exit__(exc_type, exc, traceback)
        finally:
            self.close()


def db():
    connection = sqlite3.connect(DB_PATH, timeout=10, factory=ClosingConnection)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA foreign_keys=ON')
    connection.execute('PRAGMA busy_timeout=10000')
    return connection


def initialize():
    DATA_DIR.mkdir(exist_ok=True)
    with db() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript('''
        CREATE TABLE IF NOT EXISTS cases(id TEXT PRIMARY KEY,name TEXT,created TEXT);
        CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY,case_id TEXT,name TEXT,sha TEXT,content TEXT,kind TEXT);
        CREATE TABLE IF NOT EXISTS findings(id TEXT PRIMARY KEY,case_id TEXT,kind TEXT,title TEXT,detail TEXT,evidence TEXT,status TEXT);
        CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,case_id TEXT,status TEXT,trace TEXT,created TEXT);
        CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS document_metadata(file_id TEXT PRIMARY KEY,role TEXT NOT NULL DEFAULT 'unconfirmed',bidder_id TEXT,version INTEGER NOT NULL DEFAULT 1,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(file_id) REFERENCES files(id));
        CREATE TABLE IF NOT EXISTS finding_history(event_id INTEGER PRIMARY KEY AUTOINCREMENT,finding_id TEXT NOT NULL,case_id TEXT NOT NULL,kind TEXT,title TEXT,detail TEXT,evidence TEXT,status TEXT,event_type TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE INDEX IF NOT EXISTS idx_history_case ON finding_history(case_id,event_id);
        CREATE TABLE IF NOT EXISTS review_history(event_id INTEGER PRIMARY KEY AUTOINCREMENT,finding_id TEXT NOT NULL,case_id TEXT NOT NULL,previous_status TEXT,new_status TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS finding_lifecycle(finding_id TEXT PRIMARY KEY,case_id TEXT NOT NULL,stable_key TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 1,UNIQUE(case_id,stable_key),FOREIGN KEY(finding_id) REFERENCES findings(id));
        CREATE TABLE IF NOT EXISTS finding_versions(version_id INTEGER PRIMARY KEY AUTOINCREMENT,finding_id TEXT NOT NULL,run_id TEXT NOT NULL,title TEXT,detail TEXT,evidence TEXT,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(finding_id) REFERENCES findings(id));
        CREATE TABLE IF NOT EXISTS material_role_history(event_id INTEGER PRIMARY KEY AUTOINCREMENT,file_id TEXT NOT NULL,case_id TEXT NOT NULL,old_role TEXT,old_bidder TEXT,new_role TEXT NOT NULL,new_bidder TEXT,revision INTEGER NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS screen_runs(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,material_revision INTEGER NOT NULL,result_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(case_id) REFERENCES cases(id));
        CREATE TABLE IF NOT EXISTS report_snapshots(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,material_revision INTEGER NOT NULL,review_revision INTEGER NOT NULL,snapshot_hash TEXT NOT NULL,snapshot_json TEXT NOT NULL,html_blob BLOB NOT NULL,pdf_blob BLOB NOT NULL,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS deterministic_cache(cache_key TEXT PRIMARY KEY,result_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS parse_jobs(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,name TEXT NOT NULL,status TEXT NOT NULL,pages_done INTEGER NOT NULL DEFAULT 0,pages_total INTEGER NOT NULL DEFAULT 0,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS document_parses(file_id TEXT PRIMARY KEY,parser_version TEXT NOT NULL,blocks_json TEXT NOT NULL,cells_json TEXT NOT NULL,quality_json TEXT NOT NULL,FOREIGN KEY(file_id) REFERENCES files(id));
        CREATE TABLE IF NOT EXISTS upload_failures(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,name TEXT NOT NULL,reason TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(case_id) REFERENCES cases(id));
        CREATE TABLE IF NOT EXISTS case_revisions(case_id TEXT PRIMARY KEY,revision INTEGER NOT NULL DEFAULT 0,FOREIGN KEY(case_id) REFERENCES cases(id));
        CREATE TABLE IF NOT EXISTS document_versions(file_id TEXT PRIMARY KEY,case_id TEXT NOT NULL,revision INTEGER NOT NULL,sha256 TEXT NOT NULL,role TEXT NOT NULL DEFAULT 'unconfirmed',bidder_id TEXT,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(file_id) REFERENCES files(id));
        CREATE TABLE IF NOT EXISTS evidence_records(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,file_id TEXT NOT NULL,source_location TEXT NOT NULL,excerpt TEXT NOT NULL,content_hash TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(file_id) REFERENCES files(id));
        CREATE TRIGGER IF NOT EXISTS version_new_case AFTER INSERT ON cases BEGIN
          INSERT OR IGNORE INTO case_revisions(case_id,revision) VALUES(NEW.id,0);
        END;
        CREATE TRIGGER IF NOT EXISTS version_new_file AFTER INSERT ON files BEGIN
          INSERT OR IGNORE INTO case_revisions(case_id,revision) VALUES(NEW.case_id,0);
          UPDATE case_revisions SET revision=revision+1 WHERE case_id=NEW.case_id;
          INSERT INTO document_versions(file_id,case_id,revision,sha256) SELECT NEW.id,NEW.case_id,revision,NEW.sha FROM case_revisions WHERE case_id=NEW.case_id;
        END;
        CREATE TRIGGER IF NOT EXISTS preserve_finding_before_delete BEFORE DELETE ON findings BEGIN
          INSERT INTO finding_history(finding_id,case_id,kind,title,detail,evidence,status,event_type) VALUES(OLD.id,OLD.case_id,OLD.kind,OLD.title,OLD.detail,OLD.evidence,OLD.status,'superseded');
        END;
        CREATE TRIGGER IF NOT EXISTS preserve_review_after_update AFTER UPDATE OF status ON findings WHEN OLD.status IS NOT NEW.status BEGIN
          INSERT INTO review_history(finding_id,case_id,previous_status,new_status) VALUES(OLD.id,OLD.case_id,OLD.status,NEW.status);
        END;
        CREATE TRIGGER IF NOT EXISTS metadata_on_file AFTER INSERT ON files BEGIN
          INSERT OR IGNORE INTO document_metadata(file_id) VALUES(NEW.id);
        END;
        ''')
        from backend.db.reviews import install
        install(c)
        if not c.execute('SELECT 1 FROM schema_migrations WHERE version=1').fetchone():
            c.execute("INSERT OR IGNORE INTO document_metadata(file_id) SELECT id FROM files")
            c.execute("INSERT INTO finding_history(finding_id,case_id,kind,title,detail,evidence,status,event_type) SELECT id,case_id,kind,title,detail,evidence,status,'legacy_snapshot' FROM findings")
            c.execute("INSERT INTO review_history(finding_id,case_id,previous_status,new_status) SELECT id,case_id,NULL,status FROM findings WHERE status != '待复核'")
            c.execute('INSERT INTO schema_migrations(version) VALUES(1)')

        if not c.execute('SELECT 1 FROM schema_migrations WHERE version=2').fetchone():
            c.execute('INSERT OR IGNORE INTO case_revisions(case_id,revision) SELECT id,0 FROM cases')
            c.execute("INSERT OR IGNORE INTO document_versions(file_id,case_id,revision,sha256) SELECT id,case_id,1,sha FROM files")
            c.execute('UPDATE case_revisions SET revision=1 WHERE case_id IN (SELECT DISTINCT case_id FROM files) AND revision=0')
            c.execute('INSERT INTO schema_migrations(version) VALUES(2)')
