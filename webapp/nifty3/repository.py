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
            c.execute('INSERT OR IGNORE INTO nifty3_profiles VALUES (?,?,?)',(account,json.dumps(configuration()),secrets.token_urlsafe(32)))
    def state(self,account):
        with self.connect() as c:
            row=c.execute('SELECT * FROM nifty3_profiles WHERE account=?',(account,)).fetchone()
        if not row:raise PermissionError('Unknown profile')
        return dict(config=configuration(json.loads(row['config'])),csrf=row['csrf'],
            execution_enabled=False,scheduler_status='NOT ACTIVATED',active=[],history=[])
    def authorize(self,account,token):
        if not isinstance(token,str) or not secrets.compare_digest(self.state(account)['csrf'],token):raise PermissionError('Refresh page before saving')
    def save_config(self,account,raw):
        config=configuration(raw)
        with self.connect() as c:c.execute('UPDATE nifty3_profiles SET config=? WHERE account=?',(json.dumps(config),account))
        return config
    def save_preview(self,account,payload,now):
        key=uuid.uuid4().hex;expires=now+timedelta(seconds=30)
        data={**payload,'preview_id':key,'created_at':now.isoformat(),'expires_at':expires.isoformat()}
        with self.connect() as c:
            c.execute('INSERT INTO nifty3_previews VALUES (?,?,?,?,?)',(key,account,now.isoformat(),expires.isoformat(),json.dumps(data,allow_nan=False)))
        return data
    def get_preview(self,account,key,now):
        with self.connect() as c:row=c.execute('SELECT * FROM nifty3_previews WHERE account=? AND id=?',(account,key)).fetchone()
        if not row:raise PermissionError('Preview not owned by this account')
        if row['expires_at']<=now.isoformat():raise ValueError('Preview expired; validate again')
        return json.loads(row['payload'])
