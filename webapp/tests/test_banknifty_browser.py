"""BANKNIFTY browser integration with synthetic Kite and isolated app handlers."""
import json
import logging
import os
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from textwrap import dedent, indent
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from test_banknifty_live import SDK, NOW, m, MonthlyRiskRepository, income_v2_config

ROOT = Path(__file__).resolve().parents[1]


def test_browser_approval_to_condor(tmp_path, monkeypatch, m):
    run_browser(tmp_path, monkeypatch, m)


@pytest.mark.parametrize('route', ['banknifty','nifty-plus'])
def test_scheduled_paper(tmp_path,monkeypatch,m,route):
    run_browser(tmp_path,monkeypatch,m,route)


def test_plus_condor_on_load(tmp_path,monkeypatch,m):
    run_browser(tmp_path,monkeypatch,m,'nifty-plus',condor=True)


def run_browser(tmp_path,monkeypatch,m,route=None,condor=False):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for browser test")
    modules = Path.home()/".cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules"
    if modules.exists():
        monkeypatch.setenv("NODE_PATH", str(modules))
    if subprocess.run([node, "-e", "require.resolve('playwright')"], capture_output=True).returncode:
        pytest.skip("Playwright required for browser test")
    # A sandboxed srcdoc can run in a separate browser process. Keep all assets offline.
    lib=os.environ.get("CHART_TEST_LIB")
    script=Path(lib).read_text(encoding="utf8") if lib else ""
    monkeypatch.setattr("chart_ui.LIBRARY", "<script>"+script+"</script>")
    db = tmp_path/"browser.db"
    monkeypatch.setenv("TRADING_APP_DB_PATH", str(db))
    for name in list(os.environ):
        if name.startswith("BANKNIFTY_"):
            monkeypatch.delenv(name)
    risk = MonthlyRiskRepository(db)
    risk.ensure_schema()
    risk.upsert_snapshot("demo", NOW.date())
    start = time.monotonic()

    weekend=threading.Event()
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return (NOW+timedelta(days=int(weekend.is_set()),seconds=time.monotonic()-start)).astimezone(tz)

    monkeypatch.setattr("trade_protected_execution.datetime", Clock)
    monkeypatch.setattr("banknifty.nse_reference.refresh",lambda *a,**kw:None)
    monkeypatch.setattr('banknifty.condor.sessions',lambda *_:24)
    monkeypatch.setattr('banknifty.nse_reference.current',lambda now:dict(
        source='fixture',asof=NOW.date().isoformat(),observed=NOW.isoformat(),
        constituents={f'STOCK{i}':dict(sector='fixture',weight=2) for i in range(50)}))
    trend = ["SIDEWAYS"]
    monkeypatch.setattr("banknifty.market.classify", lambda *_: trend[0])
    monkeypatch.setattr("banknifty.chart.direction", lambda *_: trend[0])

    class Market(SDK):
        def historical_data(self,token,start,end,interval):
            if interval=='day' and token==102 and (end-start).days>1000:
                return [dict(date=end-timedelta(days=i),open=50000-i,close=50001-i,high=50002-i,low=49999-i)
                        for i in range(1700) if (end-timedelta(days=i)).weekday()<5]
            if interval=='day' and (end-start).days in (373,739):
                years=1 if (end-start).days==373 else 2
                return [dict(date=end-timedelta(days=i),open=50000,close=50000,
                             high=50000+(i*2//years)%490,low=50000-(i*2//years)%490)
                        for i in range((end-start).days) if (end-timedelta(days=i)).weekday()<5]
            return super().historical_data(token,start,end,interval)

        def basket_order_margins(self,payload):
            filled={o['tradingsymbol'] for o in self.sent if o['status']=='COMPLETE'}
            if any(p['tradingsymbol'] in filled for p in payload):
                raise ValueError('Already-filled leg included in margin simulation')
            return super().basket_order_margins(payload)

        def quote(self, keys):
            book = super().quote(keys)
            for key,q in book.items():
                if route and key.startswith('NFO:') and q.get('depth',{}).get('buy'):
                    q['last_price']=q['depth']['buy'][0]['price']+0.5
                q["timestamp"] = NOW if weekend.is_set() else Clock.now(NOW.tzinfo)
                if weekend.is_set() and key.startswith("NFO:") and q.get("depth",{}).get("buy"):
                    q["last_price"]=q["depth"]["buy"][0]["price"]
                    q["depth"]={"buy":[],"sell":[]}
            return book

    kite = Market(m)
    plus = Market(m)
    for instrument in plus.master:
        instrument.update(name='NIFTY', tradingsymbol=instrument['tradingsymbol'].replace('BANKNIFTY','NIFTY'))
    get_quotes=plus.quote
    def nifty_quotes(keys):
        data=get_quotes(keys)
        for key,q in data.items():
            if key.startswith('NSE:STOCK'):
                q.update(ohlc={'close':100},last_price=100+int(key[9:])/10)
        if 'NSE:NIFTY 50' in keys:
            data['NSE:NIFTY 50'].update(last_price=50000,instrument_token=102)
        return data
    plus.quote=nifty_quotes
    selected=[kite]
    profiles = {"demo":dict(KITE_CONFIRM_LIVE_ORDER="YES",VISIBLE_TABS=["kite-setup"])}
    settings, cache = {}, {}
    def cached(key, fetch, ttl):
        if key not in cache:
            cache[key] = fetch()
        return cache[key]

    # Only compile the relevant handler blocks. Importing app starts production jobs.
    source = (ROOT/"app.py").read_text(encoding="utf-8-sig")
    def block(first, last):
        offset = source.index(first)
        return source[offset:source.index(last,offset)]
    env = dict(globals(),APP_DB_PATH=db,INDIA_TIME_ZONE=NOW.tzinfo,datetime=Clock,
        load_kite_profiles=lambda:profiles,selected_kite_profile_name=lambda:"demo",
        load_app_settings=lambda:settings,save_app_settings=settings.update,SETTINGS_LOCK=threading.RLock(),
        logger=logging.getLogger("mock"),income_cash_client=lambda a:(selected[0],profiles[a]),kite_profile_nifty_grow_enabled=lambda a:True,
        kite_profile_visible_tabs=lambda a:profiles[a]["VISIBLE_TABS"],
        profile_navigation=lambda account,visible:[(key,key) for key in visible],
        PROFILE_TAB_OPTIONS=[("banknifty","BANKNIFTY","Strategy")],
        nifty_income_config=lambda:dict(nifty_income_v2=income_v2_config(dict(live_enabled=True))),
        cached_kite_instruments=lambda k,e:k.instruments(e),cached_value=cached,
        scheduler_master_state=lambda:dict(enabled=True))
    exec(block("def first(form:", "def last(form:")+
         block("def banknifty_profile_settings(", "def recover_banknifty_profile(")+
         dedent(block("    def send_banknifty(", "    def send_nifty3(")),env)
    setup_route = block('        if request_path == "/banknifty/setup":','        if request_path.startswith("/nifty3/")')
    exec("def post(self,request_path,form):\n"+indent(dedent(setup_route),"    "),env)
    exec("def save_switch(form,profile_name,profile_values,state):\n"+indent(dedent(block(
        '                if first(form, "bn_settings_present")', '                saved_profile_values = save_kite_profile(profile_name, profile_values)')),"    "),env)
    setup_html = (block('          <h3>NIFTY+ · Iron Condor SETUP TEST','          <h3>BANKNIFTY · Balanced Iron Condor alerts')+
                  block('          <h3>BANKNIFTY · LIVE execution','        {render_profile_tab_configuration('))

    if route:
        from banknifty import alerts
        from banknifty.strategy import preferences
        from banknifty.journal import Journal
        from html import escape
        desk = alerts.PLUS if route=='nifty-plus' else alerts.BANK
        client = plus if desk==alerts.PLUS else kite
        selected[0]=client
        trend[0]='STRONG_BULL' if desk==alerts.PLUS and not condor else 'SIDEWAYS'
        for leg in client.master[:4]:
            leg['strike']+=1500 if leg['instrument_type']=='CE' else -1500
            if condor and leg['strike']==52300:
                leg['strike']=52200
            leg['tradingsymbol']=f"{desk.symbol}27JAN{leg['strike']}{leg['instrument_type']}"
        if condor:
            for i,leg in enumerate(client.master[:4]):
                strike=leg['strike']+(50 if leg['instrument_type']=='CE' else -50)
                client.master.append(dict(leg,strike=strike,instrument_token=920+i,
                    tradingsymbol=f"NIFTY27JAN{strike}{leg['instrument_type']}"))
        if desk==alerts.BANK:
            # This richer short passes the expiry payoff limits but violates the saved OTM.
            client.master.append(dict(client.master[1],strike=48400,bid=170,instrument_token=910,
                                      tradingsymbol='BANKNIFTY27JAN48400PE'))
        monkeypatch.setattr('banknifty.condor.sessions',lambda *_:24)
        monkeypatch.setattr(SDK,'place_order',lambda *a,**kw:pytest.fail('Broker submission'))
        alert=alerts.settings(desk==alerts.BANK,'paper@example.test')
        profiles['demo']=dict(VISIBLE_TABS=['banknifty','nifty-plus'],BANKNIFTY_ALERT=alert)
        repo=Journal(db,'demo',desk)
        preferences(repo,dict(revision=0,side='BOTH',lots=1,expiry=m['expiry'],
                              basis='INR_NET_PROFIT',value=500 if desk==alerts.PLUS else 1000,
                              risk=dict(optimizer='BALANCED',otm=4)))
        messages=[]
        monkeypatch.setattr(alerts,'use_ses',lambda:True)
        monkeypatch.setattr(alerts,'send_ses',lambda address,message:messages.append(message))
        exec(block('def banknifty_alert_loop(', 'def position_close_scheduler_loop('),env)
        def tick():
            # Previous interval had no signal. Verify no early rescan.
            for delta in (20,1):
                alerts.run_due(db,'demo',dict(enabled=True),lambda:NOW-timedelta(minutes=delta),
                               lambda:(None,'No eligible basket'),lambda:True,desk=desk)
            stop=threading.Event()
            stop.wait=lambda seconds:stop.set()
            env['banknifty_alert_loop'](stop)
            rows=alerts.dashboard(db,'demo',desk,alert,None,True,Clock.now(NOW.tzinfo))['rows']
            assert len(rows)==2 and rows[1]['state']=='No eligible basket'
            return dict(state=rows[0]['state'],count=len(messages))

    class Handler(BaseHTTPRequestHandler):
        send_banknifty = env["send_banknifty"]
        def log_message(self,*args):
            pass
        def send_json(self,data):
            self.send_response(200)
            self.send_header("Content-Type","application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())
        def do_GET(self):
            if self.path=="/market-mmi":
                return self.send_json(dict(ok=True,value=48,zone='Neutral'))
            if route and self.path=="/inbox":
                msg=messages[0]
                body=f"""<!doctype html><meta charset=utf-8><style>
                body{{background:#eff5f6;font:17px system-ui;color:#173847;margin:32px}}
                article{{background:white;border:1px solid #bdd5df;border-radius:15px;padding:30px}}
                strong{{color:#08736a}}h2{{font-size:23px}}pre{{font:17px/1.65 system-ui;white-space:pre-wrap}}</style>
                <article><strong>Income Desk · Test inbox · Simulated delivery</strong>
                <h2>{escape(str(msg['Subject']))}</h2>To {escape(str(msg['To']))}<hr>
                <pre>{escape(msg.get_content())}</pre></article>"""
                self.send_response(200)
                self.send_header("Content-Type","text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body.encode())
                return
            if self.path=="/nifty-plus":
                selected[0]=plus
                return self.send_banknifty(plus=True)
            if self.path=="/banknifty":
                selected[0]=kite
                return self.send_banknifty()
            if self.path!="/kite-setup":
                return self.send_error(404)
            html=eval('f"""'+setup_html+'"""',dict(APP_ROOT=ROOT,active_kite_values=profiles["demo"]))
            self.send_response(200)
            self.send_header("Content-Type","text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(('<form method="post"><select id="kite-profile-select" name="kite_profile">'
                              '<option>demo</option></select>'+html+'<button id="save">Save</button></form>').encode())
        def do_POST(self):
            form=parse_qs(self.rfile.read(int(self.headers.get("Content-Length","0"))).decode())
            if route and self.path=='/tick':
                return self.send_json(tick())
            if route and (self.path not in ('/'+route+'/preferences','/'+route+'/schedule') and
                          json.loads(form['payload'][0]).get('mode')!='PAPER'):
                return self.send_error(403)
            if self.path=="/kite-setup":
                env["save_switch"](form,"demo",profiles["demo"],SimpleNamespace())
                self.send_response(303)
                self.send_header("Location","/kite-setup")
                self.end_headers()
            elif self.path in ("/mock-weekend","/mock-friday"):
                if self.path=="/mock-weekend":
                    weekend.set()
                else:
                    weekend.clear()
                cache.clear()
                self.send_json({})
            elif self.path in ("/mock-bull","/mock-bear","/mock-neutral"):
                trend[0]={"/mock-bull":"STRONG_BULL","/mock-bear":"STRONG_BEAR","/mock-neutral":"SIDEWAYS"}[self.path]
                cache.clear()
                self.send_json({})
            elif self.path=="/mock-plus-condor":
                for i,(strike,kind,bid) in enumerate([(47800,"PE",49),(48000,"PE",90),(52000,"CE",85),(52200,"CE",39)]):
                    plus.master.append(dict(plus.master[0],tradingsymbol=f"NIFTY27JAN{strike}{kind}",
                                            strike=strike,instrument_type=kind,bid=bid,instrument_token=500+i))
                cache.clear()
                self.send_json({})
            elif self.path=="/mock-plus-mark":
                for leg in plus.master:
                    if leg['tradingsymbol']==form['symbol'][0]:
                        leg['bid']+=2
                self.send_json({})
            elif self.path=="/mock-remove-plus":
                del plus.master[-4:]
                cache.clear()
                self.send_json({})
            elif self.path=="/mock-condor":
                for i,(strike,kind,bid) in enumerate([(46900,"PE",49),(47500,"PE",150),(52500,"CE",150),(53100,"CE",49)]):
                    kite.master.append(dict(kite.master[0],tradingsymbol=f"BANKNIFTY27JAN{strike}{kind}",
                                            strike=strike,instrument_type=kind,bid=bid,instrument_token=400+i))
                cache.clear()
                self.send_json({})
            elif self.path=="/mock-remove-condor":
                del kite.master[-4:]
                cache.clear()
                self.send_json({})
            elif self.path=="/mock-otm":
                for leg in kite.master[:4]:
                    leg['strike']+=2000 if leg['instrument_type']=='CE' else -2000
                    leg['tradingsymbol']=f"BANKNIFTY27JAN{leg['strike']}{leg['instrument_type']}"
                cache.clear()
                self.send_json({})
            elif self.path=="/mock-move":
                kite.master[0]["bid"]-=1
                self.send_json({})
            elif self.path=="/mock-fill":
                i=len(kite.sent)-1
                if i==1 and not kite.sent[i]["filled_quantity"]:
                    kite.fill(i,15)
                else:
                    for j in range(i+1):
                        kite.fill(j)
                    if i==1:
                        kite.master[0]["bid"]+=2
                self.send_json({})
            elif self.path=="/mock-orders":
                self.send_json([o["transaction_type"] for o in kite.sent])
            else:
                env["post"](self,self.path,form)

    with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            if route:
                target=Path(os.environ.get('PAPER_SCREENSHOTS',tmp_path))
                target.mkdir(exist_ok=True)
                subprocess.run([node,str(ROOT/'tests/scheduled_paper.cjs'),
                                f"http://127.0.0.1:{server.server_port}",route,str(target),
                                'condor' if condor else 'scheduled'],check=True,timeout=95)
                assert not kite.sent and not plus.sent
                if condor:
                    assert not repo.active()
                    row,=[r for r in repo.records() if r['state']=='CLOSED']
                    assert [l['payload']['transaction_type'] for l in row['exit_legs']]==['BUY','BUY','SELL','SELL']
                    assert all(l['status']=='COMPLETE' and l['filled']==l['payload']['quantity'] for l in row['exit_legs'])
                else:
                    row,=repo.active()
                    assert row['state']=='OPEN'
                assert row['mode']=='PAPER'
                if route=='banknifty':
                    assert [l['payload']['transaction_type'] for l in row['exit_legs']]==['BUY','SELL']
                    assert all(l['payload']['tradingsymbol'].endswith('PE') for l in row['exit_legs'])
                if condor:
                    assert len(row['legs'])==4 and all(l['status']=='COMPLETE' and
                        l['payload']['tradingsymbol'].startswith('NIFTY') for l in row['legs'])
                    return
                assert all(l['status']=='COMPLETE' and l['filled']==l['payload']['quantity']
                           and l['payload']['tradingsymbol'] in messages[0].get_content() for l in row['legs'])
                return
            subprocess.run([node,str(Path(__file__).with_suffix(".cjs")),
                            f"http://127.0.0.1:{server.server_port}"],check=True,timeout=240)
        finally:
            server.shutdown()
    assert not plus.sent
    assert len(kite.sent)==8
    assert not any(p['quantity'] for p in kite.positions()['net'])
    assert all(o["status"]=="COMPLETE" for o in kite.sent)

