"""Read-only intraday monitoring. Deliberately has no broker execution adapter."""
from datetime import datetime, timedelta
import json
import uuid

from .intraday import IntradayRepository, configuration, ist

SETTINGS_KEY = 'nifty_intraday_profiles'


def profile_settings(settings, account):
    saved = (settings.get(SETTINGS_KEY) or {}).get(account) or {}
    return dict(config=configuration(saved.get('config')), monitor_enabled=saved.get('monitor_enabled') is True)


def settings_update(settings, account, form, action):
    """Return only our settings key for existing save_app_settings merge semantics."""
    current = profile_settings(settings, account)
    get = lambda key: str((form.get(key) or [''])[0])
    if action == 'save':
        config = dict(current['config'])
        for key in ('profit_target_inr', 'loss_trigger_inr', 'target_scaling_mode',
                    'entry_start_ist', 'entry_end_ist', 'hard_exit_ist', 'default_lots'):
            config[key] = get(key)
        # LIVE and auto-entry are not configurable until execution integration.
        config['execution_mode'] = 'PAPER'
        current['config'] = configuration(config)
    elif action in {'start', 'stop'}:
        current['monitor_enabled'] = action == 'start'
    else:
        raise ValueError('Unknown intraday control')
    rows = dict(settings.get(SETTINGS_KEY) or {})
    rows[account] = current
    return {SETTINGS_KEY: rows}


class MonitorRepository(IntradayRepository):
    def ensure_schema(self):
        super().ensure_schema()
        with self.connect() as conn:
            conn.execute('''CREATE TABLE IF NOT EXISTS nifty_intraday_monitor (
                account_id TEXT PRIMARY KEY, token TEXT, lease_until TEXT,
                last_started TEXT, last_finished TEXT, next_check TEXT,
                status TEXT NOT NULL, error_type TEXT)''')

    def setups(self, account):
        with self.connect() as conn:
            rows = conn.execute('''SELECT i.*,s.mode FROM nifty_intraday_setups i
                JOIN nifty_strategies s USING(strategy_id) WHERE s.account_id=?
                ORDER BY s.created_at DESC''', (account,)).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                item['mandate'] = json.loads(item['mandate'])
                latest = conn.execute('''SELECT * FROM nifty_intraday_observations
                    WHERE strategy_id=? ORDER BY id DESC LIMIT 1''', (item['strategy_id'],)).fetchone()
                item['observation'] = dict(latest) if latest else {}
                result.append(item)
            return result

    def accounts(self):
        with self.connect() as conn:
            return [r[0] for r in conn.execute('''SELECT DISTINCT s.account_id
                FROM nifty_intraday_setups i JOIN nifty_strategies s USING(strategy_id)
                WHERE i.status <> 'CLOSED' ''')]

    def heartbeat(self, account):
        with self.connect() as conn:
            row = conn.execute('SELECT * FROM nifty_intraday_monitor WHERE account_id=?', (account,)).fetchone()
            return dict(row) if row else {}

    def claim(self, account, now, urgent=False):
        stamp = ist(now).isoformat()
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT * FROM nifty_intraday_monitor WHERE account_id=?', (account,)).fetchone()
            if row and row['token'] and row['lease_until'] > stamp:
                return None
            if row and not urgent and row['next_check'] and row['next_check'] > stamp:
                return None
            token = uuid.uuid4().hex
            conn.execute('''INSERT INTO nifty_intraday_monitor
                (account_id,token,lease_until,last_started,next_check,status) VALUES (?,?,?,?,?,?)
                ON CONFLICT(account_id) DO UPDATE SET token=excluded.token,
                lease_until=excluded.lease_until,last_started=excluded.last_started,
                next_check=excluded.next_check,status=excluded.status,error_type=NULL''',
                (account, token, (ist(now)+timedelta(minutes=5)).isoformat(), stamp,
                 (ist(now)+timedelta(seconds=60)).isoformat(), 'RUNNING_DRY_RUN'))
            return token

    def finish(self, account, token, now, status, error_type=None):
        with self.connect() as conn:
            conn.execute('''UPDATE nifty_intraday_monitor SET token=NULL,lease_until=NULL,
                last_finished=?,status=?,error_type=? WHERE account_id=? AND token=?''',
                (ist(now).isoformat(), status, error_type, account, token))


def monitor_tick(repo, account, settings, now, session, mark_loader, force=False):
    """Persist decisions only. mark_loader returns existing fill-based analytics.

    Cutoff evaluation precedes external data access, including disconnected
    brokers. Stopping the optional monitor never suppresses a time-exit intent.
    """
    now = ist(now)
    setups = [row for row in repo.setups(account) if row['status'] != 'CLOSED']
    due = [row for row in setups if now >= ist(datetime.fromisoformat(row['mandate']['hard_exit_timestamp']))]
    urgent = any(not row['exit_reason'] for row in due)
    active = force or profile_settings(settings, account)['monitor_enabled']
    if not urgent and not (active and session.get('regular_session_open')):
        return 'STOPPED' if not active else 'OUTSIDE_SESSION'
    token = repo.claim(account, now, urgent=urgent or force)
    if not token:
        return 'BUSY_OR_ALREADY_CHECKED'
    failures = []
    decisions = False
    try:
        for row in setups:
            # Hard deadline persists even if the later broker request fails.
            if row in due:
                repo.observe(account, row['mode'], row['strategy_id'], now)
                decisions = True
            if not active or not session.get('regular_session_open'):
                continue
            try:
                mark = mark_loader(account, row, now)
                result = repo.observe(account, row['mode'], row['strategy_id'], now,
                    mark.get('estimated_total_net_pnl'), quote_verified=mark.get('verified') is True)
                decisions = decisions or bool(result)
            except Exception as exc:
                failures.append(type(exc).__name__)
        status = 'ERROR_DRY_RUN' if failures else 'EXIT_REQUIRED_NOT_SENT' if decisions else 'MONITORING_DRY_RUN' if setups else 'NO_SETUPS'
        repo.finish(account, token, now, status, ','.join(sorted(set(failures))) or None)
        return status
    except Exception as exc:
        repo.finish(account, token, now, 'ERROR_DRY_RUN', type(exc).__name__)
        raise
