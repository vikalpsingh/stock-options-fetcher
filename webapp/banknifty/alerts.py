"""Profile-scoped BANKNIFTY research alerts. No order or recovery actions."""
from contextlib import closing
from datetime import datetime
from email.headerregistry import Address
from email.errors import HeaderParseError
from email.message import EmailMessage
from email.utils import formataddr
import logging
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
        EmailTags=[{'Name': 'source', 'Value': 'banknifty'}],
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
    message['Subject'] = f"BANKNIFTY Balanced Iron Condor | {candidate['expiry']} | Net premium ₹{candidate['profit']:,.2f}"
    legs = [f"{leg['transaction_type']} {leg['quantity']} {leg['tradingsymbol']} @ ₹{leg['price']:,.2f}"
            for leg in candidate['legs']]
    message.set_content('\n'.join([
        f"Eligible research basket at {now:%d %b %Y, %H:%M IST} · {candidate['lots']} lot(s)",
        *legs, '',
        f"Net premium after estimated costs ₹{candidate['profit']:,.2f} · target ₹{candidate['target']:,.2f}",
        f"Modeled maximum loss ₹{candidate['loss']:,.2f} · ₹{candidate['loss']/candidate['lots']:,.2f} per lot",
        f"Worst entry stage ₹{candidate['stage_loss']:,.2f} · required margin ₹{candidate['margin']:,.2f}",
        'No orders placed. Prices can change. Refresh BANKNIFTY and review risk before trading.',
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


def scan(path, account, client, instruments, config, cache, clock):
    saved = preferences(Journal(path, account))
    prefs = saved['settings']
    policy = dict(positional=True, configured=True, holding='POSITIONAL', auto=False,
                  revision=saved['revision'], lots=1, basis='INR_NET_PROFIT', value=7000)
    for key in ('lots', 'basis', 'value', 'capital', 'stop'):
        if key in prefs:
            policy[key] = prefs[key]
    policy['risk'] = dict(prefs.get('risk', {}), optimizer='BALANCED')
    body = dict(mode='PAPER', policy=policy, find=True, side='BOTH', expiry=prefs.get('expiry'),
                history_settings=dict(years=1, sessions=10, percentile=70))
    result = dispatch(path, account, 'scan', body, client, instruments, config, cache, clock)
    market = result['market']
    if market.get('research') or market['quality'] != 'LIVE' or market['live_count']:
        return None, 'No fresh entry opportunity'
    if market['monthly'] not in ('GREEN', 'AMBER'):
        return None, 'Check monthly risk approval'
    for c in result['ranked']['BOTH']:
        if (c['id'] == result['best'] and c['eligible'] and not c['blocks']
                and c['target'] and 0 < c['target'] <= c['profit']
                and c['loss'] <= c['budget']['basket_limit']
                and max(c['loss'], c['stage_loss']) <= min(10000*c['lots'], c['stage_cap'])
                and all(w['loss'] <= w['limit'] for w in c['budget']['sides'].values())):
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


def run_due(path, account, alert, clock, evaluate, still_enabled, send=deliver):
    now = clock().astimezone(IST)
    if alert.get('enabled') is not True or not get_nse_market_session(now)['new_entries_allowed']:
        return
    stamp = int(now.timestamp())
    with closing(sqlite3.connect(path)) as db:
        with db:
            db.execute('''CREATE TABLE IF NOT EXISTS banknifty_alerts(
                account TEXT PRIMARY KEY, checked INTEGER NOT NULL, state TEXT NOT NULL,
                last_signal TEXT)''')
            claimed = db.execute('''INSERT INTO banknifty_alerts(account,checked,state) VALUES(?,?,'Scanning')
                ON CONFLICT(account) DO UPDATE SET checked=excluded.checked,state=excluded.state
                WHERE checked<=?''', (account, stamp, stamp-INTERVAL)).rowcount
            if not claimed:
                return
            previous = db.execute('SELECT last_signal FROM banknifty_alerts WHERE account=?', (account,)).fetchone()[0]
        signal = previous
        state = 'Scan failed'
        try:
            recipient = settings(True, alert.get('recipient'))['recipient']
            candidate, state = evaluate()
            if candidate is None:
                signal = None
            else:
                key = f"{now.date()}|{candidate['id']}"
                if key == previous:
                    state = 'Same basket already emailed'
                elif not still_enabled() or not get_nse_market_session(clock())['new_entries_allowed']:
                    state = 'Delivery stopped'
                else:
                    state = 'Email failed · check Amazon SES' if use_ses() else 'Email failed · check SMTP'
                    send(recipient, candidate, clock().astimezone(IST))
                    state, signal = 'Email sent', key
        except Exception as exc:
            LOG.warning('BANKNIFTY_ALERT_FAILED type=%s', type(exc).__name__)
        with db:
            db.execute('UPDATE banknifty_alerts SET state=?,last_signal=? WHERE account=? AND checked=?',
                       (state, signal, account, stamp))
        return state
