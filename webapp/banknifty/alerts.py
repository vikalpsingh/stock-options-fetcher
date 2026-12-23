"""Profile-scoped index research alerts. No order or recovery actions."""
from contextlib import closing
from datetime import datetime
from email.headerregistry import Address
from email.errors import HeaderParseError
from email.message import EmailMessage
from email.utils import formataddr
import json
import logging
from .index_spec import BANK, PLUS
import os
import smtplib
import sqlite3
import ssl

from nifty_options_engine.market_session import IST, get_nse_market_session
from .journal import Journal
from .service import dispatch
from .strategy import preferences

LOG = logging.getLogger(__name__)
INTERVAL = 20 * 60


def settings(enabled, recipient):
    recipient = str(recipient or '').strip()
    if enabled or recipient:
        try:
            mailbox = Address(addr_spec=recipient)
            if (not recipient.isascii() or len(recipient) > 254 or not mailbox.username
                    or '.' not in mailbox.domain or mailbox.addr_spec != recipient):
                raise ValueError
        except (ValueError, IndexError, SyntaxError, HeaderParseError):
            raise ValueError('Enter one valid BANKNIFTY alert email address in Kite Setup.') from None
    return dict(enabled=enabled is True, recipient=recipient)


def mail_config():
    host = os.getenv('SMTP_HOST', '').strip()
    user = os.getenv('SMTP_USER', '').strip()
    password = os.getenv('SMTP_PASSWORD', '')
    sender = os.getenv('SMTP_FROM', user).strip()
    port = int(os.getenv('SMTP_PORT', '587'))
    if not host or not user or not password or not 1 <= port <= 65535:
        raise ValueError('SMTP configuration incomplete')
    return host, port, user, password, settings(True, sender)['recipient']


def use_ses():
    return bool(os.getenv('SES_REGION') or os.getenv('EMAIL_FROM') or not os.getenv('SMTP_HOST'))


def ses_config():
    region = os.getenv('SES_REGION', '').strip()
    sender = settings(True, os.getenv('EMAIL_FROM'))['recipient']
    name = os.getenv('EMAIL_FROM_NAME', 'Income Desk').strip()
    if not region or '\r' in name or '\n' in name:
        raise ValueError('Invalid SES configuration')
    return region, formataddr((name, sender)), os.getenv('SES_CONFIGURATION_SET', '').strip()


def send_ses(recipient, message):
    import boto3
    from botocore.config import Config
    region, sender, configuration_set = ses_config()
    request = dict(
        FromEmailAddress=sender, Destination={'ToAddresses': [recipient]},
        Content={'Simple': {
            'Subject': {'Data': str(message['Subject']), 'Charset': 'UTF-8'},
            'Body': {'Text': {'Data': message.get_content(), 'Charset': 'UTF-8'}},
        }},
        EmailTags=[{'Name': 'source', 'Value': 'nifty-plus' if str(message['Subject']).startswith('NIFTY+') else 'banknifty'}],
    )
    if configuration_set:
        request['ConfigurationSetName'] = configuration_set
    # Use the AWS credential chain. Do not retry ambiguous sends via another provider.
    client = boto3.client('sesv2', region_name=region,
                          config=Config(connect_timeout=5, read_timeout=20, retries={'total_max_attempts': 1}))
    if not client.send_email(**request).get('MessageId'):
        raise RuntimeError('SES acceptance unconfirmed')


def mail_status():
    if use_ses():
        try:
            region, _, _ = ses_config()
            import boto3
        except ValueError:
            return 'Amazon SES needs SES_REGION and EMAIL_FROM on the server.'
        except ImportError:
            return 'Amazon SES needs boto3 from webapp/requirements.txt.'
        return f'Amazon SES · {region} · credentials and delivery not verified.'
    try:
        mail_config()
    except ValueError:
        return 'Email unavailable. Configure SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD and SMTP_FROM on the server.'
    return 'SMTP configured. Delivery is checked when an opportunity qualifies.'


def deliver(recipient, candidate, now):
    message = EmailMessage()
    message['To'] = recipient
    title = 'NIFTY+' if candidate.get('underlying') == PLUS.symbol else 'BANKNIFTY Balanced Iron Condor'
    message['Subject'] = f"{title} | {candidate['expiry']} | Net premium ₹{candidate['profit']:,.2f}"
    legs = [f"{leg['transaction_type']} {leg['quantity']} {leg['tradingsymbol']} @ ₹{leg['price']:,.2f}"
            for leg in candidate['legs']]
    message.set_content('\n'.join([
        f"Eligible research basket at {now:%d %b %Y, %H:%M IST} · {candidate['lots']} lot(s)",
        *legs, '',
        f"Net premium after estimated costs ₹{candidate['profit']:,.2f} · target ₹{candidate['target']:,.2f}",
        f"Modeled maximum loss ₹{candidate['loss']:,.2f} · ₹{candidate['loss']/candidate['lots']:,.2f} per lot",
        f"Worst entry stage ₹{candidate['stage_loss']:,.2f} · required margin ₹{candidate['margin']:,.2f}",
        'No orders placed. Prices can change. Open the desk’s 20-minute checks and recheck the basket before trading.',
    ]))
    if use_ses():
        return send_ses(recipient, message)
    host, port, user, password, sender = mail_config()
    message['From'] = sender
    context = ssl.create_default_context()
    connection = (smtplib.SMTP_SSL(host, port, timeout=15, context=context) if port == 465
                  else smtplib.SMTP(host, port, timeout=15))
    with connection as smtp:
        if port != 465:
            smtp.starttls(context=context)
        smtp.login(user, password)
        smtp.send_message(message)


def scan(path, account, client, instruments, config, cache, clock, desk=BANK):
    saved = preferences(Journal(path, account, desk))
    prefs = saved['settings']
    policy = dict(positional=True, configured=True, holding='POSITIONAL', auto=False,
                  revision=saved['revision'], lots=1, basis='INR_NET_PROFIT', value=7000)
    for key in ('lots', 'basis', 'value', 'capital', 'stop'):
        if key in prefs:
            policy[key] = prefs[key]
    policy['risk'] = dict(prefs.get('risk', {}))
    policy['risk'].setdefault('optimizer','BALANCED')
    if desk == BANK and policy['risk']['optimizer'] != 'BALANCED':
        return None, 'Save Balanced optimizer for scheduled order review'
    body = dict(mode='PAPER', policy=policy, find=True, side='BOTH', expiry=prefs.get('expiry'),
                history_settings=dict(years=1, sessions=10, percentile=70))
    if desk == PLUS:
        policy.update(positional=prefs.get('condor', True), holding=prefs.get('holding','POSITIONAL'),
                      basis=prefs.get('basis','EARLY_EXIT_REALIZED_NET_PROFIT'), value=prefs.get('value',6000))
        policy['risk'].setdefault('otm',4)
        body.update(compare=True, history_settings=dict(years=2,sessions=20,percentile=80))
    result = dispatch(path, account, 'scan', body, client, instruments, config, cache, clock, desk=desk)
    return qualify(result, desk)


def verify_match(result, desk, expected):
    candidate, reason = qualify(result, desk)
    if not candidate or candidate['id'] != expected:
        raise ValueError('Scheduled basket no longer qualifies. ' +
                         (reason if not candidate else 'Top selection changed. Run a new scan.'))
    result['best'] = expected


def qualify(result, desk):
    market = result['market']
    if market.get('research') or market.get('cached') or market['quality'] != 'LIVE' or market['live_count']:
        return None, 'No fresh entry opportunity'
    if market['monthly'] not in ('GREEN', 'AMBER'):
        return None, 'Check monthly risk approval'
    if desk == BANK:
        if market.get('condor_sessions') is None:
            return None, 'Trading calendar unverified through expiry · refresh BANKNIFTY'
        if market['condor_sessions'] <= 20:
            return None, 'Select an expiry more than 20 trading sessions away'
    match = result['highlight']['id'] if desk == PLUS else result['best']
    if desk == PLUS and not match:
        return None, result['highlight']['reason']
    for c in (c for group in result['ranked'].values() for c in group):
        if (c['id'] == match and c['eligible'] and not c['blocks']
                and c['target'] and 0 < c['target'] <= c['profit']
                and c['loss'] <= c['budget']['basket_limit']
                and max(c['loss'], c['stage_loss']) <= min(10000*c['lots'], c['stage_cap'])
                and all(w['loss'] <= w['limit'] for w in c['budget']['sides'].values())):
            if desk == BANK and (c.get('side') != 'BOTH' or len(c.get('legs', [])) != 4
                                 or not c.get('policy', {}).get('positional')):
                return None, 'A four-leg positional basket is required'
            return c, 'Qualified'
    return None, 'No eligible basket'


def status(path, account):
    try:
        with closing(sqlite3.connect(path)) as db:
            row = db.execute('SELECT checked, state FROM banknifty_alerts WHERE account=?', (account,)).fetchone()
    except sqlite3.OperationalError:
        row = None
    return (f"{datetime.fromtimestamp(row[0], IST):%d %b %H:%M IST} · {row[1]}" if row
            else 'Waiting for first scheduled scan')


def run_due(path, account, alert, clock, evaluate, still_enabled, send=deliver, *, desk=BANK, email=True):
    now = clock().astimezone(IST)
    if alert.get('enabled') is not True or not get_nse_market_session(now)['new_entries_allowed']:
        return
    table = 'banknifty_alerts' if desk == BANK else 'nifty_plus_alerts'
    stamp = int(now.timestamp())
    with closing(sqlite3.connect(path)) as db:
        with db:
            db.execute(f'''CREATE TABLE IF NOT EXISTS {table}(
                account TEXT PRIMARY KEY, checked INTEGER NOT NULL, state TEXT NOT NULL,
                last_signal TEXT)''')
            claimed = db.execute(f'''INSERT INTO {table}(account,checked,state) VALUES(?,?,'Scanning')
                ON CONFLICT(account) DO UPDATE SET checked=excluded.checked,state=excluded.state
                WHERE checked<=?''', (account, stamp, stamp-INTERVAL)).rowcount
            if not claimed:
                return
            previous = db.execute(f'SELECT last_signal FROM {table} WHERE account=?', (account,)).fetchone()[0]
        signal = previous
        state = 'Scan failed'
        try:
            candidate = None
            candidate, state = evaluate()
            if candidate is None:
                signal = None
            elif not email:
                state = 'Qualified · screen only'
            else:
                key = f"{now.date()}|{candidate['id']}"
                if key == previous:
                    state = 'Same basket already emailed'
                elif not still_enabled() or not get_nse_market_session(clock())['new_entries_allowed']:
                    state = 'Delivery stopped'
                else:
                    state = 'Email failed · check Amazon SES' if use_ses() else 'Email failed · check SMTP'
                    send(settings(True, alert.get('recipient'))['recipient'], candidate, clock().astimezone(IST))
                    state, signal = 'Email sent', key
        except Exception as exc:
            LOG.warning('BANKNIFTY_ALERT_FAILED type=%s', type(exc).__name__)
        with db:
            updated = db.execute(f'UPDATE {table} SET state=?,last_signal=? WHERE account=? AND checked=?',
                       (state, signal, account, stamp))
            if updated.rowcount:
                record(db, account, desk, stamp, state, candidate)
        return state


def record(db, account, desk, stamp, state, candidate):
    db.execute("""CREATE TABLE IF NOT EXISTS index_checks(
        account TEXT, desk TEXT, checked INTEGER, state TEXT, basket TEXT,
        PRIMARY KEY(account,desk,checked))""")
    # Persist research fields only. Never store executable payloads or review tokens here.
    basket = None
    if candidate:
        snapshot = {k: candidate.get(k) for k in (
            'id','expiry','policy','lots','profit','loss','stage_loss','margin','target','side','stop')}
        snapshot['legs'] = [{k: leg[k] for k in ('tradingsymbol','quantity','transaction_type','price')}
                            for leg in candidate.get('legs', [])]
        basket = json.dumps(snapshot, allow_nan=False)
    db.execute('INSERT INTO index_checks VALUES(?,?,?,?,?)', (account,desk.origin,stamp,state,basket))


def schedule(path, account, desk, alert, command=None):
    """Existing BANK email opt-ins run by default until explicitly paused."""
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS index_schedules(
            account TEXT, desk TEXT, running INTEGER, mail INTEGER,
            PRIMARY KEY(account,desk))""")
        key = (account,desk.origin)
        if command is not None:
            if command not in ('start','start-mail','stop'):
                raise ValueError('Unknown schedule action')
            if command == 'start-mail':
                settings(True,alert.get('recipient'))
            db.execute('INSERT OR REPLACE INTO index_schedules VALUES(?,?,?,?)',
                       (*key,command!='stop',command=='start-mail'))
        row = db.execute('SELECT running,mail FROM index_schedules WHERE account=? AND desk=?',key).fetchone()
        legacy = desk == BANK and alert.get('enabled') is True
        running = bool(row[0]) if row else legacy
        mail = legacy if desk == BANK else bool(row and row[1] and alert.get('recipient'))
        return dict(running=running, email=running and mail, can_mail=bool(alert.get('recipient')), bank_mail=legacy)


def entry_controls(path, account, command=None):
    """BANKNIFTY only. A saved ceiling never authorizes automatic submission."""
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS bank_entry_controls(
            account TEXT PRIMARY KEY, paused INTEGER NOT NULL DEFAULT 0,
            daily_limit INTEGER NOT NULL DEFAULT 1 CHECK(daily_limit IN (0,1)))""")
        if command is not None:
            db.execute('INSERT OR IGNORE INTO bank_entry_controls(account) VALUES(?)',(account,))
            if command in ('pause-manual','resume-manual'):
                db.execute('UPDATE bank_entry_controls SET paused=? WHERE account=?',
                           (command=='pause-manual',account))
            elif command in ('limit-0','limit-1'):
                db.execute('UPDATE bank_entry_controls SET daily_limit=? WHERE account=?',
                           (int(command[-1]),account))
            else:
                raise ValueError('Invalid entry setting')
        row=db.execute('SELECT paused,daily_limit FROM bank_entry_controls WHERE account=?',
                       (account,)).fetchone() or (0,1)
        return dict(manual_paused=bool(row[0]),auto_limit=row[1],auto_entry=False)


def dashboard(path, account, desk, alert, command, master, now):
    controls={}
    if desk==BANK:
        setting=command if command in ('pause-manual','resume-manual','limit-0','limit-1') else None
        controls=entry_controls(path,account,setting)
        if setting:
            command=None
    result = schedule(path,account,desk,alert,command)
    result.update(controls)
    now = now.astimezone(IST)
    window = get_nse_market_session(now)['new_entries_allowed']
    result.update(master=bool(master),window=window,rows=[])
    with closing(sqlite3.connect(path)) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='index_checks'").fetchone():
            for stamp,state,basket in db.execute("""SELECT checked,state,basket FROM index_checks
                    WHERE account=? AND desk=? ORDER BY checked DESC LIMIT 30""",(account,desk.origin)):
                fresh = 0 <= now.timestamp()-stamp < INTERVAL
                result['rows'].append(dict(time=stamp*1000,state=state,basket=json.loads(basket) if basket else None,
                    actionable=bool(basket and fresh and window and not result['rows'])))
    return result
