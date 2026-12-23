from datetime import timedelta
from pathlib import Path
import sys
import threading
from unittest.mock import Mock

import pytest

from banknifty import alerts
from banknifty.journal import Journal
from banknifty.strategy import preferences
from test_banknifty import NOW, m, income_v2_config
from test_banknifty_live import SDK, MonthlyRiskRepository


def test_bank_entry_controls(tmp_path):
    path=tmp_path/'controls.db'
    controls=alerts.entry_controls
    assert controls(path,'a')==dict(auto_entry=False,auto_limit=1,manual_paused=False)
    controls(path,'a','limit-0')
    controls(path,'a','pause-manual')
    assert controls(path,'a')['auto_limit']==0
    assert not controls(path,'b')['manual_paused']
    for action in ('review','enter'):
        for mode in ('PAPER','LIVE'):
            with pytest.raises(ValueError,match='entries are paused'):
                alerts.dispatch(path,'a',action,dict(mode=mode,id='old',ack=True),None,None,None,None,None)
    for invalid in ('limit-2','enable-auto'):
        with pytest.raises(ValueError):
            controls(path,'a',invalid)
    assert not controls(path,'a','resume-manual')['manual_paused']


@pytest.fixture(autouse=True)
def isolated_mail(monkeypatch):
    for name in ('SES_REGION','EMAIL_FROM','EMAIL_FROM_NAME','SES_CONFIGURATION_SET','SMTP_HOST'):
        monkeypatch.delenv(name, raising=False)


def test_ses_delivery(monkeypatch):
    sdk, config=Mock(), Mock()
    monkeypatch.setitem(sys.modules,'boto3',sdk)
    monkeypatch.setitem(sys.modules,'botocore.config',config)
    monkeypatch.setattr(alerts.smtplib,'SMTP',Mock(side_effect=AssertionError))
    for name,value in dict(SES_REGION='ap-south-1',EMAIL_FROM='alerts@example.com',
                           EMAIL_FROM_NAME='Income Desk',SES_CONFIGURATION_SET='mock-alerts',
                           SMTP_HOST='unused.example.com').items():
        monkeypatch.setenv(name,value)
    client=sdk.client.return_value
    client.send_email.return_value={'MessageId':'mock'}
    basket=dict(expiry='2027-01-25',profit=3000,lots=1,legs=[],target=2000,
                loss=8000,stage_loss=9000,margin=70000)
    alerts.deliver('recipient@example.com',basket,NOW)
    sdk.client.assert_called_once_with('sesv2',region_name='ap-south-1',config=config.Config.return_value)
    assert config.Config.call_args.kwargs['retries']=={'total_max_attempts':1}
    args=client.send_email.call_args.kwargs
    assert args['FromEmailAddress']=='Income Desk <alerts@example.com>'
    assert args['ConfigurationSetName']=='mock-alerts'
    assert args['Destination']=={'ToAddresses':['recipient@example.com']}
    assert '₹3,000.00' in args['Content']['Simple']['Subject']['Data']
    monkeypatch.delenv('SES_CONFIGURATION_SET')
    client.send_email.side_effect=TimeoutError()
    with pytest.raises(TimeoutError):
        alerts.deliver('recipient@example.com',basket,NOW)
    assert client.send_email.call_count==2
    assert 'ConfigurationSetName' not in client.send_email.call_args.kwargs


@pytest.mark.parametrize('master', [False, True])
def test_worker_dispatch_only_enabled_profiles(tmp_path, monkeypatch, master):
    source=(Path(__file__).resolve().parents[1]/'app.py').read_text(encoding='utf-8-sig')
    worker=source[source.index('def banknifty_alert_loop('):source.index('def position_close_scheduler_loop(')]
    stop=threading.Event()
    monkeypatch.setattr(stop,'wait',lambda seconds:stop.set())
    run=Mock()
    monkeypatch.setattr(alerts,'run_due',run)
    profiles={'one':{'BANKNIFTY_ALERT':alerts.settings(True,'one@example.com')},
              'two':{'BANKNIFTY_ALERT':alerts.settings(False,'two@example.com')}}
    refresh=Mock()
    monkeypatch.setattr('banknifty.nse_reference.refresh',refresh)
    ns=dict(threading=threading,datetime=alerts.datetime,INDIA_TIME_ZONE=alerts.IST, APP_DB_PATH=tmp_path/'job.db',
            scheduler_master_state=lambda:{'enabled':master}, load_kite_profiles=lambda:profiles)
    exec(worker,ns)
    ns['banknifty_alert_loop'](stop)
    assert refresh.call_count==run.call_count==int(master)
    if master:
        assert refresh.call_args.kwargs==dict(calendar_only=True)
    if master:
        assert run.call_args.args[1:3]==('one',profiles['one']['BANKNIFTY_ALERT'])


@pytest.mark.parametrize('bad', ['', 'a', 'a@', 'a@example.com,b@example.com',
                                'x@example.com\nBcc:y@example.com', 'x@local'])
def test_recipient_validation(bad):
    with pytest.raises(ValueError):
        alerts.settings(True,bad)


def test_schedule_and_deduplication(tmp_path):
    db = tmp_path/'mock.db'
    recipient = alerts.settings(True, 'alerts@example.com')
    candidate = dict(id='mock')
    evaluate = Mock(return_value=(candidate, 'Qualified'))
    send = Mock()
    def tick(minutes, account='a', enabled=True):
        return alerts.run_due(db, account, recipient, lambda:NOW+timedelta(minutes=minutes),
                              evaluate, lambda:enabled, send)
    assert tick(-180) is None
    assert tick(1440) is None
    assert tick(0)=='Email sent'
    assert tick(0) is None and tick(19) is None
    assert tick(20)=='Same basket already emailed'
    assert evaluate.call_count==2 and send.call_count==1
    assert tick(20,'b')=='Email sent'
    evaluate.return_value = None,'No eligible basket'
    assert tick(40)=='No eligible basket'
    evaluate.return_value = candidate,'Qualified'
    assert tick(60,enabled=False)=='Delivery stopped'
    send.side_effect=TimeoutError('private')
    assert tick(80)=='Email failed · check Amazon SES'
    send.side_effect=None
    assert tick(100)=='Email sent'
    assert 'Email sent' in alerts.status(db,'a')


def test_scan_and_email(tmp_path,monkeypatch,m):
    db=tmp_path/'mock.db'
    monkeypatch.setenv('TRADING_APP_DB_PATH',str(db))
    monkeypatch.setattr('banknifty.market.classify',lambda *_:'SIDEWAYS')
    monkeypatch.setattr('banknifty.condor.sessions',lambda *_:24)
    for leg in m['chain'].values():
        leg['strike']+=1500 if leg['instrument_type']=='CE' else -1500
        leg['tradingsymbol']=f"BANKNIFTY27JAN{leg['strike']}{leg['instrument_type']}"
    kite=SDK(m)
    risk=MonthlyRiskRepository(db)
    risk.ensure_schema()
    repo=Journal(db,'demo')
    def save(value, cap=10000):
        preferences(repo,dict(revision=preferences(repo)['revision'],side='BOTH',lots=1,
                              basis='INR_NET_PROFIT',value=value,expiry=m['expiry'],
                              risk=dict(optimizer='BALANCED',otm=4,per_lot=cap)))
    def scan():
        return alerts.scan(db,'demo',kite,kite.master,income_v2_config({}),
                           lambda k,f,t:f(),lambda:NOW)
    save(1000)
    assert scan()[0] is None
    risk.upsert_snapshot('demo',NOW.date())
    basket, state=scan()
    assert state=='Qualified' and basket['target']==1000
    assert basket['profit']>=1000 and basket['loss']<=10000
    assert len(basket['legs'])==4
    alerts.run_due(db,'demo',dict(enabled=True),lambda:NOW,lambda:(basket,state),
                   lambda:True,Mock(),email=False)
    row=alerts.dashboard(db,'demo',alerts.BANK,{},None,True,NOW)['rows'][0]
    saved=row['basket']
    assert row['actionable'] and len(saved['legs'])==4
    request=dict(mode='PAPER',expiry=saved['expiry'],policy=saved['policy'],side='BOTH',find=True,
                 history_settings=dict(years=1,sessions=10,percentile=70))
    def dispatch(action):
        return alerts.dispatch(db,'demo',action,request,kite,kite.master,income_v2_config({}),
                               lambda k,f,t:f(),lambda:NOW)
    fresh=dispatch('scan')
    with pytest.raises(ValueError,match='selection changed'):
        alerts.verify_match(fresh,alerts.BANK,'different')
    alerts.verify_match(fresh,alerts.BANK,saved['id'])
    for sessions in (None,20):
        blocked=dict(fresh,market=dict(fresh['market'],condor_sessions=sessions))
        assert alerts.qualify(blocked,alerts.BANK)[0] is None
    request['symbols']=basket['symbols']
    review=dispatch('review')
    assert review['review'] and review['selected']['id']==saved['id']
    assert not kite.sent
    for k,v in dict(SMTP_HOST='smtp.example.com',SMTP_USER='sender@example.com',
                    SMTP_PASSWORD='mock-only',SMTP_FROM='sender@example.com',SMTP_PORT='587').items():
        monkeypatch.setenv(k,v)
    from unittest.mock import MagicMock
    transport=MagicMock()
    monkeypatch.setattr(alerts.smtplib,'SMTP',transport)
    monkeypatch.setattr(alerts.smtplib,'SMTP_SSL',Mock(side_effect=AssertionError))
    alerts.deliver('alerts@example.com',basket,NOW)
    smtp=transport.return_value.__enter__.return_value
    smtp.starttls.assert_called_once()
    smtp.send_message.assert_called_once()
    msg=smtp.send_message.call_args.args[0]
    assert msg['To']=='alerts@example.com'
    assert all(s in msg.get_content() for s in basket['symbols'])
    assert 'mock-only' not in str(msg)
    save(50000)
    assert scan()[0] is None
    save(1000,100)
    assert scan()[0] is None
    assert not kite.sent


def test_schedule_channels_history_and_isolation(tmp_path):
    db = tmp_path/'checks.db'
    bank, plus = alerts.BANK, alerts.PLUS
    alert = alerts.settings(True,'demo@example.com')
    def read(desk=bank, account='demo', command=None, minutes=0):
        return alerts.dashboard(db,account,desk,alert,command,True,NOW+timedelta(minutes=minutes))
    assert read()['email'] and not read(plus)['running']
    assert not read(command='stop')['running'] and not read()['running']
    assert read(plus,command='start-mail')['email']
    assert read(command='start')['running']
    send = Mock(side_effect=TimeoutError())
    candidate = dict(id='mock',order_payloads=['excluded'])
    for desk in (bank,plus):
        alerts.run_due(db,'demo',alert,lambda:NOW,lambda:(candidate,'Qualified'),
                       lambda:True,send,desk=desk,email=desk==plus)
    assert send.call_count == 1
    assert read()['rows'][0]['state']=='Qualified · screen only'
    row = read(plus)['rows'][0]
    assert row['actionable'] and 'Email failed' in row['state']
    assert 'order_payloads' not in row['basket']
    assert not read(account='other')['rows']
    assert not read(minutes=20)['rows'][0]['actionable']
    alerts.run_due(db,'demo',alert,lambda:NOW+timedelta(minutes=20),
                   lambda:(None,'No eligible basket'),lambda:True,send)
    rows = read(minutes=21)['rows']
    assert len(rows)==2 and not any(r['actionable'] for r in rows)


def test_plus_requires_weighted_match_and_uses_own_settings(tmp_path,monkeypatch):
    path = tmp_path/'plus.db'
    candidate = dict(id='match',eligible=True,blocks=[],target=1000,profit=2000,
                     loss=5000,stage_loss=6000,lots=1,stage_cap=10000,
                     budget=dict(basket_limit=10000,sides={'PE':dict(loss=5000,limit=6000)}))
    response = dict(market=dict(quality='LIVE',live_count=0,monthly='GREEN'),
                    best='match',ranked={'PE':[candidate]},highlight=dict(id=None,reason='No breadth'))
    dispatcher = Mock(return_value=response)
    monkeypatch.setattr(alerts,'dispatch',dispatcher)
    def scan():
        return alerts.scan(path,'demo',None,[],{},None,lambda:NOW,alerts.PLUS)
    assert scan()==(None,'No breadth')
    assert dispatcher.call_args.kwargs['desk']==alerts.PLUS
    policy=dispatcher.call_args.args[3]['policy']
    assert policy['value']==6000 and not policy['auto']
    response['highlight']['id']='match'
    assert scan()==(candidate,'Qualified')
    candidate['stage_loss']=10001
    assert scan()[0] is None
