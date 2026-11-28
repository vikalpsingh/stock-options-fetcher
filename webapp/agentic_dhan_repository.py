"""Account/mode-isolated AgenticDhan metadata; fills remain in the TRADE ledger."""
import json
import sqlite3
from datetime import datetime, timezone
from agentic_dhan import amount


class AgentRepository:
    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS agentic_dhan_config (
                account TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS agentic_dhan_positions (
                account TEXT NOT NULL, mode TEXT NOT NULL, execution_id TEXT NOT NULL,
                data TEXT NOT NULL, PRIMARY KEY(account,mode,execution_id));
            CREATE TABLE IF NOT EXISTS agentic_dhan_intents (
                account TEXT NOT NULL, mode TEXT NOT NULL, intent_key TEXT NOT NULL,
                data TEXT NOT NULL, PRIMARY KEY(account,mode,intent_key));
            CREATE TABLE IF NOT EXISTS agentic_dhan_events (
                id INTEGER PRIMARY KEY, account TEXT NOT NULL, mode TEXT NOT NULL,
                stamp TEXT NOT NULL, event TEXT NOT NULL, data TEXT NOT NULL);
            ''')

    def connect(self):
        db=sqlite3.connect(self.path,timeout=15)
        db.row_factory=sqlite3.Row
        return db

    def config(self, account):
        with self.connect() as db:
            row=db.execute('SELECT data FROM agentic_dhan_config WHERE account=?',(account,)).fetchone()
        return json.loads(row['data']) if row else dict(enabled=False,mode='PAPER',capital_limit=None,broker='KITE')

    def save_config(self, account, capital_limit, profile_enabled=None, settings=None):
        capital=amount(capital_limit)
        if capital<=0:
            raise ValueError('Capital limit must be positive.')
        config=self.config(account)
        from agentic_dhan_config import policy
        config.update(policy(settings if settings is not None else config))
        config.update(capital_limit=str(capital),enabled=False)
        if profile_enabled is not None:
            if type(profile_enabled) is not bool:
                raise ValueError('Profile enable setting must be boolean.')
            config['profile_enabled']=profile_enabled
        with self.connect() as db:
            db.execute('INSERT INTO agentic_dhan_config VALUES (?,?) ON CONFLICT(account) DO UPDATE SET data=excluded.data',
                       (account,json.dumps(config)))
        return config

    def claim_intent(self, account, mode, key, payload):
        """Reserve before submission. Ambiguous outcomes keep the claim across restart."""
        if mode not in {'PAPER','LIVE'}:
            raise ValueError('Invalid execution mode.')
        with self.connect() as db:
            cur=db.execute('INSERT OR IGNORE INTO agentic_dhan_intents VALUES (?,?,?,?)',
                           (account,mode,key,json.dumps(payload,allow_nan=False)))
            return cur.rowcount==1

    def register(self, account, mode, execution_id, capital, opened_at):
        capital=amount(capital)
        if capital<=0 or mode not in {'PAPER','LIVE'}:
            raise ValueError('Verified positive capital and valid mode required.')
        payload=dict(execution_id=execution_id,initial_capital=str(capital),capital_verified=True,
                     opened_at=opened_at,state='ENTRY_PENDING')
        with self.connect() as db:
            db.execute('INSERT OR IGNORE INTO agentic_dhan_positions VALUES (?,?,?,?)',
                       (account,mode,execution_id,json.dumps(payload)))

    def positions(self, account, mode):
        with self.connect() as db:
            rows=db.execute('SELECT data FROM agentic_dhan_positions WHERE account=? AND mode=?',(account,mode)).fetchall()
        return [json.loads(row['data']) for row in rows]

    def entry_cooldown(self, account, mode, now):
        """Read durable ownership, not scan history. Never imply broker exposure is clear.

        Initial policy is stricter than symbol cooldown: one strategy per account
        per IST day, and no new entry while an older intent remains unresolved.
        PAPER and LIVE are checked separately; portfolio risk is a separate gate.
        """
        from app_time import to_ist
        if mode not in {'PAPER', 'LIVE'}:
            raise ValueError('Invalid execution mode.')
        now = to_ist(now)
        reasons = []
        with self.connect() as db:
            positions = db.execute('SELECT data FROM agentic_dhan_positions WHERE account=? AND mode=?',
                                   (account, mode)).fetchall()
            intents = db.execute('SELECT data FROM agentic_dhan_intents WHERE account=? AND mode=?',
                                 (account, mode)).fetchall()
        try:
            for rows, stamp_key, state_key in ((positions, 'opened_at', 'state'),
                                               (intents, 'created_at', 'status')):
                for row in rows:
                    data = json.loads(row['data'])
                    if data.get(state_key) != 'CLOSED':
                        reasons.append('Existing AgenticDhan exposure or unresolved entry requires reconciliation')
                    stamp = to_ist(datetime.fromisoformat(data[stamp_key]))
                    if stamp > now:
                        reasons.append('Entry history timestamp is in the future')
                    elif stamp.date() == now.date():
                        reasons.append('Account entry cooldown: one strategy per IST trading day')
        except (KeyError, ValueError, TypeError):
            reasons.append('Entry ownership history is incomplete; reconciliation required')
        return dict(allowed=not reasons, reasons=list(dict.fromkeys(reasons)),
                    asof=now.isoformat(), mode=mode)

    def audit(self, account, mode, event, data):
        # Callers supply IDs, decisions and numeric metrics only, never raw SDK errors.
        with self.connect() as db:
            db.execute('INSERT INTO agentic_dhan_events(account,mode,stamp,event,data) VALUES (?,?,?,?,?)',
                       (account,mode,datetime.now(timezone.utc).isoformat(),event,json.dumps(data,allow_nan=False)))

    def reserve_entry(self, account, day, payload):
        """One unresolved agent entry per account; claim and busy check are atomic."""
        key='agentic:PAPER:'+day
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            prior=db.execute('SELECT data FROM agentic_dhan_intents WHERE account=? AND mode=? AND intent_key=?',
                             (account,'PAPER',key)).fetchone()
            if prior:
                return key,json.loads(prior['data']),False
            # Unresolved intents remain blocking even after midnight/restart.
            for row in db.execute('SELECT data FROM agentic_dhan_intents WHERE account=? AND mode=?',(account,'PAPER')):
                if json.loads(row['data']).get('status') != 'CLOSED':
                    raise PermissionError('Agent already owns an unresolved execution; reconcile it first.')
            db.execute('INSERT INTO agentic_dhan_intents VALUES (?,?,?,?)',
                       (account,'PAPER',key,json.dumps(payload,allow_nan=False)))
        return key,payload,True

    def intent(self, account, key):
        with self.connect() as db:
            row=db.execute('SELECT data FROM agentic_dhan_intents WHERE account=? AND mode=? AND intent_key=?',
                           (account,'PAPER',key)).fetchone()
        if not row:
            raise PermissionError('Agent intent not found for this account.')
        return json.loads(row['data'])

    def set_monitor(self, account, enabled, acknowledged=False):
        config=self.config(account)
        if enabled and (not acknowledged or not config.get('profile_enabled')):
            raise PermissionError('Enable this profile and acknowledge the PAPER closing mandate.')
        config.update(monitor_enabled=bool(enabled),monitor_mode='PAPER')
        with self.connect() as db:
            db.execute('INSERT INTO agentic_dhan_config VALUES (?,?) ON CONFLICT(account) DO UPDATE SET data=excluded.data',
                       (account,json.dumps(config)))
        return config

    def monitor_accounts(self):
        with self.connect() as db:
            rows=db.execute('SELECT account,data FROM agentic_dhan_config').fetchall()
        return [r['account'] for r in rows if json.loads(r['data']).get('monitor_enabled')]

    def claim_monitor(self, account, minute):
        import uuid
        token=uuid.uuid4().hex
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS agentic_dhan_monitor (account TEXT PRIMARY KEY, minute TEXT, token TEXT, status TEXT, detail TEXT)')
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT * FROM agentic_dhan_monitor WHERE account=?',(account,)).fetchone()
            if row and (row['token'] or row['minute']==minute):
                return None
            db.execute('INSERT INTO agentic_dhan_monitor VALUES (?,?,?,?,?) ON CONFLICT(account) DO UPDATE SET minute=excluded.minute,token=excluded.token,status=excluded.status,detail=excluded.detail',
                       (account,minute,token,'RUNNING',''))
        return token

    def finish_monitor(self, account, token, status, detail):
        with self.connect() as db:
            db.execute('UPDATE agentic_dhan_monitor SET token=NULL,status=?,detail=? WHERE account=? AND token=?',
                       (status,json.dumps(detail,allow_nan=False),account,token))

    def monitor_status(self, account):
        with self.connect() as db:
            exists=db.execute("SELECT 1 FROM sqlite_master WHERE name='agentic_dhan_monitor'").fetchone()
            row=db.execute('SELECT minute,status,detail FROM agentic_dhan_monitor WHERE account=?',(account,)).fetchone() if exists else None
        return dict(row) if row else dict(status='NOT RUN',minute=None,detail='')

    def sync_position(self, account, record):
        with self.connect() as db:
            row=db.execute('SELECT data FROM agentic_dhan_positions WHERE account=? AND mode=? AND execution_id=?',
                           (account,record['mode'],record['id'])).fetchone()
            if not row:raise PermissionError('Execution is not owned by AgenticDhan.')
            data=json.loads(row['data'])
            data['state']=record['state']
            db.execute('UPDATE agentic_dhan_positions SET data=? WHERE account=? AND mode=? AND execution_id=?',
                       (json.dumps(data),account,record['mode'],record['id']))
            if record['state']=='CLOSED':
                for intent in db.execute('SELECT intent_key,data FROM agentic_dhan_intents WHERE account=? AND mode=?',(account,record['mode'])).fetchall():
                    if intent['intent_key']=='agentic:'+record['mode']+':'+data['opened_at'][:10]:
                        content=json.loads(intent['data']);content['status']='CLOSED'
                        db.execute('UPDATE agentic_dhan_intents SET data=? WHERE account=? AND mode=? AND intent_key=?',
                                   (json.dumps(content),account,record['mode'],intent['intent_key']))

    def set_scheduler(self, account, enabled, acknowledged=False, now=None):
        from app_time import to_ist
        config=self.config(account)
        if enabled and (not acknowledged or not config.get('profile_enabled') or amount(config.get('capital_limit'))<=0):
            raise PermissionError('Enable the profile, set capital, and acknowledge the PAPER entry/exit mandate.')
        config.update(enabled=bool(enabled),monitor_enabled=bool(enabled),mode='PAPER',monitor_mode='PAPER')
        if enabled:
            config['scheduler_started_at']=to_ist(now or datetime.now(timezone.utc)).isoformat()
        with self.connect() as db:
            db.execute('INSERT INTO agentic_dhan_config VALUES (?,?) ON CONFLICT(account) DO UPDATE SET data=excluded.data',
                       (account,json.dumps(config)))
        return config

    def claim_scan(self, account, day):
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS agentic_dhan_scans(account TEXT,day TEXT,status TEXT,detail TEXT,PRIMARY KEY(account,day))')
            cur=db.execute('INSERT OR IGNORE INTO agentic_dhan_scans VALUES (?,?,?,?)',(account,day,'SCANNING',''))
            return cur.rowcount==1

    def finish_scan(self, account, day, status, detail=''):
        with self.connect() as db:
            db.execute('UPDATE agentic_dhan_scans SET status=?,detail=? WHERE account=? AND day=?',(status,detail,account,day))

    def scan_status(self, account):
        with self.connect() as db:
            exists=db.execute("SELECT 1 FROM sqlite_master WHERE name='agentic_dhan_scans'").fetchone()
            row=db.execute('SELECT day,status,detail FROM agentic_dhan_scans WHERE account=? ORDER BY day DESC LIMIT 1',(account,)).fetchone() if exists else None
        return dict(row) if row else dict(status='WAITING FOR 10:00',day=None,detail='')
