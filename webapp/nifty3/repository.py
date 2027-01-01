"""Additive account-scoped state in the existing application SQLite database."""
import json
import secrets
import sqlite3
import uuid
from datetime import timedelta
from .domain import configuration


class Repository:
    def __init__(self,path):self.path=path
    def connect(self):
        conn=sqlite3.connect(self.path,timeout=10);conn.row_factory=sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        return conn
    def initialize(self,account):
        with self.connect() as c:
            c.executescript('''CREATE TABLE IF NOT EXISTS nifty3_profiles(
                account TEXT PRIMARY KEY,config TEXT NOT NULL,csrf TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS nifty3_previews(
                id TEXT PRIMARY KEY,account TEXT NOT NULL,created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,payload TEXT NOT NULL,
                FOREIGN KEY(account) REFERENCES nifty3_profiles(account));
                CREATE INDEX IF NOT EXISTS nifty3_preview_account ON nifty3_previews(account,created_at);''')
            c.execute('''CREATE TABLE IF NOT EXISTS nifty3_submissions(
                account TEXT, preview_id TEXT, execution_id TEXT,
                PRIMARY KEY(account,preview_id))''')
            c.execute('INSERT OR IGNORE INTO nifty3_profiles VALUES (?,?,?)',(account,json.dumps(configuration()),secrets.token_urlsafe(32)))
    def state(self,account):
        with self.connect() as c:
            row=c.execute('SELECT * FROM nifty3_profiles WHERE account=?',(account,)).fetchone()
        if not row:raise PermissionError('Unknown profile')
        return dict(config=configuration(json.loads(row['config'])),csrf=row['csrf'],
            execution_enabled=configuration(json.loads(row['config']))['execution_mode']=='LIVE',
            scheduler_status='AUTOMATED EXITS NOT ACTIVATED',active=self.submissions(account),history=[])

    def submissions(self,account):
        with self.connect() as c:
            if not c.execute("SELECT 1 FROM sqlite_master WHERE name='trade_protected_execution'").fetchone():
                return []
            # Keep durable submission links for duplicate prevention and history.
            # Do not let recent closed attempts hide an older unresolved entry.
            return [dict(r) for r in c.execute('''
                SELECT s.preview_id, s.execution_id, json_extract(t.data,'$.state') AS state,
                       json_extract(t.data,'$.entry_stopped_at') IS NOT NULL AS stopped,
                       json_array_length(t.data,'$.exit_legs')>0 AS exiting
                FROM nifty3_submissions s JOIN trade_protected_execution t
                  ON t.id=s.execution_id AND t.account_id=s.account
                WHERE s.account=? AND json_extract(t.data,'$.origin')='NIFTY3'
                  AND json_extract(t.data,'$.state')!='CLOSED'
                ORDER BY stopped, s.rowid DESC''',(account,))]

    def submission(self,account,preview_id):
        with self.connect() as c:
            row=c.execute('SELECT execution_id FROM nifty3_submissions WHERE account=? AND preview_id=?',(account,preview_id)).fetchone()
        return (True,row['execution_id']) if row else (False,None)

    def claim_submission(self,account,preview_id):
        with self.connect() as c:
            return c.execute('INSERT OR IGNORE INTO nifty3_submissions VALUES(?,?,NULL)',(account,preview_id)).rowcount==1

    def link_submission(self,account,preview_id,execution_id):
        with self.connect() as c:
            c.execute('UPDATE nifty3_submissions SET execution_id=? WHERE account=? AND preview_id=? AND execution_id IS NULL',
                      (execution_id,account,preview_id))
    def authorize(self,account,token):
        if not isinstance(token,str) or not secrets.compare_digest(self.state(account)['csrf'],token):raise PermissionError('Refresh page before saving')
    def save_config(self,account,raw):
        config=configuration(raw)
        with self.connect() as c:c.execute('UPDATE nifty3_profiles SET config=? WHERE account=?',(json.dumps(config),account))
        return config
    def save_preview(self,account,payload,now):
        key=uuid.uuid4().hex
        # All review snapshots expire after 30 seconds; refresh creates a new ID.
        expires=now+timedelta(seconds=30)
        data={**payload,'preview_id':key,'created_at':now.isoformat(),'expires_at':expires.isoformat()}
        with self.connect() as c:
            c.execute('INSERT INTO nifty3_previews VALUES (?,?,?,?,?)',(key,account,now.isoformat(),expires.isoformat(),json.dumps(data,allow_nan=False)))
        return data
    def get_preview(self,account,key,now,*,allow_expired=False):
        with self.connect() as c:row=c.execute('SELECT * FROM nifty3_previews WHERE account=? AND id=?',(account,key)).fetchone()
        if not row:raise PermissionError('Preview not owned by this account')
        if not allow_expired and row['expires_at']<=now.isoformat():raise ValueError('Preview expired; validate again')
        return json.loads(row['payload'])

    def update_preview(self,account,data):
        with self.connect() as c:
            saved=c.execute('''UPDATE nifty3_previews SET expires_at=?,payload=? WHERE account=? AND id=?
                             AND json_extract(payload,'$.entry_stopped_at') IS NULL''',
                            (data['expires_at'],json.dumps(data,allow_nan=False),account,data['preview_id']))
            if saved.rowcount!=1:
                raise PermissionError('Review stopped or unavailable. Generate a new basket.')
