"""SQLite access and additive, repeatable migration from the prototype."""
import json
import sqlite3
import hashlib
from pathlib import Path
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
    # Synchronize the rule fingerprint before exposing a connection, so every
    # existing case and checkpoint observes a new revision when rules change.
    if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='quote_rule_state'").fetchone():
        from backend.tools.pricing import rule_config
        from backend.tools.participation import THRESHOLD
        payload=json.dumps({'quote':rule_config(),'high_quote_threshold':str(THRESHOLD)},sort_keys=True,separators=(',',':')).encode()
        fingerprint=hashlib.sha256(payload).hexdigest()
        current=connection.execute('SELECT fingerprint FROM quote_rule_state WHERE id=1').fetchone()
        if not current or current['fingerprint']!=fingerprint:
            connection.execute('BEGIN IMMEDIATE')
            current=connection.execute('SELECT fingerprint FROM quote_rule_state WHERE id=1').fetchone()
            if not current: connection.execute('INSERT INTO quote_rule_state VALUES(1,?)',(fingerprint,))
            elif current['fingerprint']!=fingerprint:
                connection.execute('UPDATE case_revisions SET revision=revision+1')
                connection.execute('UPDATE quote_rule_state SET fingerprint=? WHERE id=1',(fingerprint,))
            connection.commit()
    return connection


def initialize():
    DATA_DIR.mkdir(exist_ok=True)
    with db() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript('''
        CREATE TABLE IF NOT EXISTS cases(id TEXT PRIMARY KEY,name TEXT,created TEXT);
        CREATE TABLE IF NOT EXISTS case_display_numbers(sequence INTEGER PRIMARY KEY AUTOINCREMENT,case_id TEXT NOT NULL UNIQUE,FOREIGN KEY(case_id) REFERENCES cases(id));
        CREATE TABLE IF NOT EXISTS deleted_cases(case_id TEXT PRIMARY KEY,deleted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(case_id) REFERENCES cases(id));
        CREATE TABLE IF NOT EXISTS business_events(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,source_system TEXT NOT NULL,external_event_id TEXT NOT NULL,bidder_id TEXT NOT NULL,lot_id TEXT NOT NULL,event_type TEXT NOT NULL,occurred_at TEXT NOT NULL,received_at TEXT NOT NULL,supersedes_event_id TEXT UNIQUE,event_json TEXT NOT NULL,UNIQUE(source_system,external_event_id),FOREIGN KEY(case_id) REFERENCES cases(id),FOREIGN KEY(supersedes_event_id) REFERENCES business_events(id));
        CREATE INDEX IF NOT EXISTS business_events_case_time ON business_events(case_id,occurred_at,id);
        CREATE TABLE IF NOT EXISTS business_bidders(case_id TEXT NOT NULL,lot_id TEXT NOT NULL,bidder_id TEXT NOT NULL,source_system TEXT NOT NULL,PRIMARY KEY(case_id,lot_id,bidder_id,source_system),FOREIGN KEY(case_id) REFERENCES cases(id));
        CREATE TABLE IF NOT EXISTS business_coverage(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,lot_id TEXT NOT NULL,bidder_id TEXT NOT NULL,source_system TEXT NOT NULL,kind TEXT NOT NULL,start TEXT NOT NULL,end TEXT NOT NULL,source_ref TEXT NOT NULL,FOREIGN KEY(case_id) REFERENCES cases(id));
        CREATE TABLE IF NOT EXISTS business_controls(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,lot_id TEXT NOT NULL,amount TEXT NOT NULL,currency TEXT NOT NULL,tax_basis TEXT NOT NULL,price_basis TEXT NOT NULL,source_ref TEXT NOT NULL,FOREIGN KEY(case_id) REFERENCES cases(id));
        CREATE TABLE IF NOT EXISTS project_lot_scope(case_id TEXT PRIMARY KEY,mode TEXT NOT NULL,lot_id TEXT NOT NULL DEFAULT '',FOREIGN KEY(case_id) REFERENCES cases(id));
        CREATE TABLE IF NOT EXISTS business_scope(case_id TEXT PRIMARY KEY,lot_id TEXT NOT NULL,bidder_id TEXT NOT NULL,other_bidder_id TEXT,start_at TEXT NOT NULL,end_at TEXT NOT NULL,FOREIGN KEY(case_id) REFERENCES cases(id));
        CREATE TABLE IF NOT EXISTS business_event_revisions(case_id TEXT PRIMARY KEY,revision INTEGER NOT NULL,FOREIGN KEY(case_id) REFERENCES cases(id));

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
        CREATE TABLE IF NOT EXISTS quote_rule_state(id INTEGER PRIMARY KEY CHECK(id=1),fingerprint TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS s8_rule_state(id INTEGER PRIMARY KEY CHECK(id=1),fingerprint TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS quote_counterevidence(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,code TEXT NOT NULL,spec TEXT NOT NULL,unit TEXT NOT NULL,evidence_id TEXT NOT NULL,note TEXT NOT NULL,revision INTEGER NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(case_id) REFERENCES cases(id),FOREIGN KEY(evidence_id) REFERENCES evidence_records(id));
        CREATE TABLE IF NOT EXISTS ocr_quote_reviews(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,file_id TEXT NOT NULL,row_id TEXT NOT NULL,revision INTEGER NOT NULL,status TEXT NOT NULL,payload_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(file_id) REFERENCES files(id),FOREIGN KEY(case_id) REFERENCES cases(id));
        CREATE INDEX IF NOT EXISTS ocr_quote_reviews_lookup ON ocr_quote_reviews(case_id,file_id,row_id,revision);
        CREATE TABLE IF NOT EXISTS confirmed_bidder_names(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,bidder_id TEXT NOT NULL,name TEXT NOT NULL,evidence_id TEXT NOT NULL,revision INTEGER NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(case_id) REFERENCES cases(id),FOREIGN KEY(evidence_id) REFERENCES evidence_records(id));
        CREATE TABLE IF NOT EXISTS confirmed_bidder_identifiers(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,bidder_id TEXT NOT NULL,identifier TEXT NOT NULL,evidence_id TEXT NOT NULL,revision INTEGER NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(case_id) REFERENCES cases(id),FOREIGN KEY(evidence_id) REFERENCES evidence_records(id));
        CREATE TABLE IF NOT EXISTS s8_records(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,lot_id TEXT NOT NULL,bidder_id TEXT NOT NULL,source_system TEXT NOT NULL,external_id TEXT NOT NULL,kind TEXT NOT NULL,revision INTEGER NOT NULL,record_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,UNIQUE(source_system,external_id),FOREIGN KEY(case_id) REFERENCES cases(id));
        CREATE INDEX IF NOT EXISTS s8_records_case ON s8_records(case_id,revision);
        CREATE TABLE IF NOT EXISTS auto_annotations(file_id TEXT PRIMARY KEY,case_id TEXT NOT NULL,result_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(file_id) REFERENCES files(id),FOREIGN KEY(case_id) REFERENCES cases(id));
        CREATE TABLE IF NOT EXISTS auto_bidder_names(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,bidder_id TEXT NOT NULL,name TEXT NOT NULL,evidence_id TEXT NOT NULL,label_evidence_id TEXT,revision INTEGER NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,UNIQUE(case_id,bidder_id,name,evidence_id),FOREIGN KEY(case_id) REFERENCES cases(id),FOREIGN KEY(evidence_id) REFERENCES evidence_records(id));
        CREATE TABLE IF NOT EXISTS auto_bidder_identifiers(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,bidder_id TEXT NOT NULL,identifier TEXT NOT NULL,evidence_id TEXT NOT NULL,name_evidence_id TEXT NOT NULL,label_evidence_id TEXT,revision INTEGER NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,UNIQUE(case_id,bidder_id,identifier,evidence_id),FOREIGN KEY(case_id) REFERENCES cases(id),FOREIGN KEY(evidence_id) REFERENCES evidence_records(id));
        CREATE TABLE IF NOT EXISTS s8_document_lots(id INTEGER PRIMARY KEY AUTOINCREMENT,case_id TEXT NOT NULL,file_id TEXT NOT NULL,lot_id TEXT NOT NULL,revision INTEGER NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(case_id) REFERENCES cases(id),FOREIGN KEY(file_id) REFERENCES files(id));
        CREATE TABLE IF NOT EXISTS s8_platform_records(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,lot_id TEXT NOT NULL,bidder_id TEXT NOT NULL,source_system TEXT NOT NULL,external_record_id TEXT NOT NULL,kind TEXT NOT NULL,supersedes_id TEXT UNIQUE,revision INTEGER NOT NULL,payload TEXT NOT NULL,payload_hash TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,UNIQUE(source_system,external_record_id),FOREIGN KEY(case_id) REFERENCES cases(id),FOREIGN KEY(supersedes_id) REFERENCES s8_platform_records(id));
        CREATE INDEX IF NOT EXISTS s8_platform_case ON s8_platform_records(case_id,revision);
        CREATE TABLE IF NOT EXISTS quote_basis_history(id INTEGER PRIMARY KEY AUTOINCREMENT,file_id TEXT NOT NULL,case_id TEXT NOT NULL,basis TEXT NOT NULL,revision INTEGER NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(file_id) REFERENCES files(id));
        CREATE TABLE IF NOT EXISTS material_role_history(event_id INTEGER PRIMARY KEY AUTOINCREMENT,file_id TEXT NOT NULL,case_id TEXT NOT NULL,old_role TEXT,old_bidder TEXT,new_role TEXT NOT NULL,new_bidder TEXT,revision INTEGER NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS screen_runs(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,material_revision INTEGER NOT NULL,result_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(case_id) REFERENCES cases(id));
        CREATE TABLE IF NOT EXISTS report_snapshots(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,material_revision INTEGER NOT NULL,review_revision INTEGER NOT NULL,snapshot_hash TEXT NOT NULL,snapshot_json TEXT NOT NULL,html_blob BLOB NOT NULL,pdf_blob BLOB NOT NULL,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS deterministic_cache(cache_key TEXT PRIMARY KEY,result_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS parse_jobs(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,name TEXT NOT NULL,status TEXT NOT NULL,pages_done INTEGER NOT NULL DEFAULT 0,pages_total INTEGER NOT NULL DEFAULT 0,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS parse_uploads(id TEXT PRIMARY KEY,case_id TEXT NOT NULL,kind TEXT NOT NULL,sha TEXT NOT NULL,bytes INTEGER NOT NULL,cancel_requested INTEGER NOT NULL DEFAULT 0,result_json TEXT);
        CREATE TABLE IF NOT EXISTS parse_page_checkpoints(case_id TEXT NOT NULL,job_id TEXT NOT NULL,page INTEGER NOT NULL,payload_json TEXT NOT NULL,PRIMARY KEY(job_id,page));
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
        identifier_columns={row['name'] for row in c.execute('PRAGMA table_info(auto_bidder_identifiers)')}
        if 'label_evidence_id' not in identifier_columns:c.execute('ALTER TABLE auto_bidder_identifiers ADD COLUMN label_evidence_id TEXT')
        name_columns={row['name'] for row in c.execute('PRAGMA table_info(auto_bidder_names)')}
        if 'label_evidence_id' not in name_columns:c.execute('ALTER TABLE auto_bidder_names ADD COLUMN label_evidence_id TEXT')
        platform_columns={row['name'] for row in c.execute('PRAGMA table_info(s8_platform_records)')}
        if 'payload_hash' not in platform_columns:
            c.execute("ALTER TABLE s8_platform_records ADD COLUMN payload_hash TEXT NOT NULL DEFAULT ''")
            for row in c.execute('SELECT id,payload FROM s8_platform_records').fetchall():
                c.execute('UPDATE s8_platform_records SET payload_hash=? WHERE id=?',(hashlib.sha256(row['payload'].encode()).hexdigest(),row['id']))
        from backend.tools.pricing import rule_config
        from backend.tools.participation import THRESHOLD
        fingerprint=hashlib.sha256(json.dumps({'quote':rule_config(),'high_quote_threshold':str(THRESHOLD)},sort_keys=True,separators=(',',':')).encode()).hexdigest()
        c.execute('INSERT OR IGNORE INTO quote_rule_state VALUES(1,?)',(fingerprint,))
        from backend.s9.checkpoints import install as install_s9
        install_s9(c)
        from backend.db.reviews import install
        install(c)
        s8_paths=[Path(__file__).resolve().parent/'reviews.py',Path(__file__).resolve().parent.parent/'tools'/'s8_identity.py',Path(__file__).resolve().parent.parent/'tools'/'s8_mixed.py']
        s8_fingerprint=hashlib.sha256(b''.join(path.read_bytes() for path in s8_paths)).hexdigest()
        previous=c.execute('SELECT fingerprint FROM s8_rule_state WHERE id=1').fetchone()
        if not previous or previous['fingerprint']!=s8_fingerprint:
            c.execute("UPDATE case_revisions SET revision=revision+1 WHERE case_id IN (SELECT case_id FROM case_findings WHERE kind IN ('screen_bid_handlers','screen_management_members','inspect_mixed_documents') UNION SELECT case_id FROM s8_records UNION SELECT case_id FROM s8_platform_records)")
            c.execute('INSERT INTO s8_rule_state(id,fingerprint) VALUES(1,?) ON CONFLICT(id) DO UPDATE SET fingerprint=excluded.fingerprint',(s8_fingerprint,))

        c.execute('INSERT INTO case_display_numbers(case_id) SELECT id FROM cases WHERE NOT EXISTS (SELECT 1 FROM case_display_numbers n WHERE n.case_id=cases.id) ORDER BY created,id')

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
