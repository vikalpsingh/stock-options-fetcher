"""Profile-scoped INCOME configuration and immutable evaluated snapshots."""
import json,sqlite3,secrets
from contextlib import closing
from datetime import datetime
from income_cash_policy import DEFAULTS,SEEDS,dec,symbol

class Repository:
    def __init__(self,path):self.path=str(path)
    def connect(self):
        db=sqlite3.connect(self.path,timeout=15)
        db.executescript('''CREATE TABLE IF NOT EXISTS income_cash_config(profile TEXT PRIMARY KEY,payload TEXT);
        CREATE TABLE IF NOT EXISTS income_cash_watch(profile TEXT,symbol TEXT,payload TEXT,PRIMARY KEY(profile,symbol));
        CREATE TABLE IF NOT EXISTS income_cash_sources(source TEXT PRIMARY KEY,profile TEXT,payload TEXT);
        CREATE TABLE IF NOT EXISTS income_cash_snapshots(profile TEXT PRIMARY KEY,payload TEXT);
        CREATE TABLE IF NOT EXISTS income_cash_reviews(id TEXT PRIMARY KEY,profile TEXT,payload TEXT,state TEXT);
        ''')
        return db
    def settings(self,profile):
        with self.connect() as db:
            row=db.execute('SELECT payload FROM income_cash_config WHERE profile=?',(profile,)).fetchone()
            for stock in SEEDS:db.execute('INSERT OR IGNORE INTO income_cash_watch VALUES(?,?,?)',(profile,stock,json.dumps(dict(approved=False,ceiling=None))))
            watch={s:json.loads(p) for s,p in db.execute('SELECT symbol,payload FROM income_cash_watch WHERE profile=?',(profile,))}
            sources=[json.loads(p) for p, in db.execute('SELECT payload FROM income_cash_sources WHERE profile=?',(profile,))]
        return {**DEFAULTS,**(json.loads(row[0]) if row else {})},watch,sources
    def configure(self,profile,values):
        config={}
        for key in DEFAULTS:
            value=dec(values[key])
            if value<0 or (key.endswith('_pct') and value>100):raise ValueError('Configuration outside allowed range')
            config[key]=str(value)
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO income_cash_config VALUES(?,?)',(profile,json.dumps(config)))
            db.execute('DELETE FROM income_cash_snapshots WHERE profile=?',(profile,))
    def watch(self,profile,stock,approved,ceiling,valid_stocks):
        self.watch_many(profile,[(stock,approved,ceiling)],valid_stocks)

    def watch_many(self,profile,changes,valid_stocks):
        """Validate every row before updating the shared INCOME watchlist."""
        pending={}
        for stock,approved,ceiling in changes:
            stock=symbol(stock)
            if stock not in valid_stocks or stock in pending or type(approved) is not bool:
                raise ValueError("Invalid or duplicate NSE put stock")
            ceiling=str(dec(ceiling)) if ceiling else None
            if ceiling is not None and dec(ceiling)<=0:
                raise ValueError("Purchase ceiling must be positive")
            pending[stock]=json.dumps(dict(approved=approved,ceiling=ceiling))
        if not pending:
            raise ValueError("Select at least one stock")
        with closing(self.connect()) as db, db:
            db.executemany("INSERT OR REPLACE INTO income_cash_watch VALUES(?,?,?)",
                           [(profile,stock,payload) for stock,payload in pending.items()])
            db.execute("DELETE FROM income_cash_snapshots WHERE profile=?",(profile,))

    def source(self,profile,key,kind,amount,deadline):
        if not key or kind not in {'BANK','PLEDGED','LIQUID_FUND'} or dec(amount)<0:raise ValueError('Invalid reserve declaration')
        datetime.fromisoformat(deadline)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            existing=db.execute('SELECT profile FROM income_cash_sources WHERE source=?',(key.strip().upper(),)).fetchone()
            if existing and existing[0]!=profile:raise ValueError('Reserve source already allocated to another profile')
            payload=dict(source=key.strip().upper(),kind=kind,amount=str(dec(amount)),deadline=deadline)
            db.execute('INSERT OR REPLACE INTO income_cash_sources VALUES(?,?,?)',(payload['source'],profile,json.dumps(payload)))
    def ops_cash(self, scope, amounts=None):
        """Three external planning balances per authenticated account, in integer paise."""
        from contextlib import closing
        import re
        # The original mom column stores Shanti. Keep the data in place.
        names = ("Shanti", "Vikalp", "Monika")
        if amounts is not None:
            if set(amounts)!=set(names) or any(
                    not re.fullmatch(r"[0-9]{1,12}(?:[.][0-9]{1,2})?",str(v)) for v in amounts.values()):
                raise ValueError("Enter all three cash amounts in rupees with up to two decimal places.")
            values = [int(dec(amounts[k])*100) for k in names]
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS ops_cash(
                scope TEXT PRIMARY KEY, vikalp INTEGER, mom INTEGER, monika INTEGER)""")
            if amounts is not None:
                db.execute("INSERT OR REPLACE INTO ops_cash(scope,mom,vikalp,monika) VALUES(?,?,?,?)",(scope,*values))
            row = db.execute("SELECT mom,vikalp,monika FROM ops_cash WHERE scope=?",(scope,)).fetchone()
        return {k:dec(v)/100 for k,v in zip(names,row or (0,0,0))}

    def snapshot(self,profile,data=None):
        with self.connect() as db:
            if data is not None:db.execute('INSERT OR REPLACE INTO income_cash_snapshots VALUES(?,?)',(profile,json.dumps(data,default=str)))
            row=db.execute('SELECT payload FROM income_cash_snapshots WHERE profile=?',(profile,)).fetchone()
        return json.loads(row[0]) if row else None
    def review(self,profile,payload):
        key=secrets.token_urlsafe(24)
        with self.connect() as db:db.execute('INSERT INTO income_cash_reviews VALUES(?,?,?,?)',(key,profile,json.dumps(payload,default=str),'REVIEW'))
        return key
    def claim(self,profile,key):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT payload,state FROM income_cash_reviews WHERE id=? AND profile=?',(key,profile)).fetchone()
            if not row or row[1]!='REVIEW':raise PermissionError('Review missing or already submitted; reconcile before retry')
            db.execute("UPDATE income_cash_reviews SET state='SUBMITTING' WHERE id=?",(key,))
        return json.loads(row[0])

    def reserve_submission(self,profile,review,snapshot):
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS income_cash_pending(profile TEXT PRIMARY KEY,payload TEXT)')
            try:db.execute('INSERT INTO income_cash_pending VALUES(?,?)',(profile,json.dumps(dict(review=review,snapshot=snapshot))))
            except sqlite3.IntegrityError:raise PermissionError('Prior INCOME submission needs broker reconciliation; duplicate cash allocation blocked')

    def record_order(self,profile,result):
        with self.connect() as db:
            row=db.execute('SELECT payload FROM income_cash_pending WHERE profile=?',(profile,)).fetchone()
            if row:
                data=json.loads(row[0]);data['order_id']=result.get('order_id')
                db.execute('UPDATE income_cash_pending SET payload=? WHERE profile=?',(json.dumps(data),profile))
    def reconcile_pending(self,profile,orders,positions):
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS income_cash_pending(profile TEXT PRIMARY KEY,payload TEXT)')
            row=db.execute('SELECT payload FROM income_cash_pending WHERE profile=?',(profile,)).fetchone()
            if not row:return True
            data=json.loads(row[0]);oid=data.get('order_id');snap=data['snapshot']
            if snap.get('barrier'):
                # A CE/TRADE reservation needs a terminal order and a matched net delta.
                return False
            matched=[o for o in orders or [] if str(o.get('order_id'))==str(oid) and oid]
            if len(matched)!=1:return False
            o=matched[0]
            if o.get('tradingsymbol')!=snap['symbol'] or o.get('transaction_type')!='SELL' or int(o.get('quantity',0))!=snap['quantity']:return False
            filled=int(o.get('filled_quantity',0))
            short=sum(-int(p['quantity']) for p in positions or [] if p.get('tradingsymbol')==snap['symbol'] and p.get('product')=='NRML' and int(p['quantity'])<0)
            if short<filled:return False
            # Fresh broker orders/positions now carry all pending/fill obligations.
            return db.execute('DELETE FROM income_cash_pending WHERE profile=? AND payload=?',(profile,row[0])).rowcount==1
