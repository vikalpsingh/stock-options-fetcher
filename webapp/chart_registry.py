"""Profile-isolated chart watchlists; seed identities are never broker tokens."""
import json
import sqlite3

CATEGORIES = ('Index', 'Indian Stocks')
INDIAN = '''BAJFINANCE|Bajaj Finance
BANCOINDIA|Banco Products
CAMS|Computer Age Management Services
CAPLIPOINT|Caplin Point Laboratories
CDSL|Central Depository Services
COFORGE|Coforge
EPACK|Epack Durable
ETERNAL|Eternal
FIEMIND|FIEM Industries
HAVELLS|Havells India
HCLTECH|HCL Technologies
INDRAMEDCO|Indraprastha Medical Corporation
INFY|Infosys — NSE equity
JAYKAY|Jaykay Enterprises
JYOTICNC|Jyoti CNC Automation
LATENTVIEW|Latent View Analytics
LTM|LTM Limited
MAXIND|Max India
MAZDOCK|Mazagon Dock Shipbuilders
MEGATHERM|Megatherm Induction
MPHASIS|Mphasis
MSTCLTD|MSTC
NATCOPHARM|Natco Pharma
NAUKRI|Info Edge
NAZARA|Nazara Technologies
NTPC|NTPC
NUVAMA|Nuvama Wealth Management
OLAELEC|Ola Electric Mobility
PAKKA|Pakka
PERSISTENT|Persistent Systems
PFC|Power Finance Corporation
PGEL|PG Electroplast
RVNL|Rail Vikas Nigam
SCHNEIDER|Schneider Electric Infrastructure
SHAILY|Shaily Engineering Plastics
TATACONSUM|Tata Consumer Products
TCS|Tata Consultancy Services
TECHM|Tech Mahindra
TITAN|Titan Company
UNITDSPR|United Spirits
WAAREEENER|Waaree Energies
ZENTEC|Zen Technologies'''
INDEX = [
    ('NI225','Nikkei 225','JP','Index','JPY'),('HSI','Hang Seng','HK','Index','HKD'),
    ('KOSPI','KOSPI Composite','KR','Index','KRW'),('NIFTY','Nifty 50','NSE','Index','INR'),
    ('BANKNIFTY','Nifty Bank','NSE','Index','INR'),('CNXIT','Nifty IT','NSE','Index','INR'),
    ('FTSE','UK 100','UK','Index','GBP'),('NDX','Nasdaq 100','US','Index','USD'),
    ('SPX','S&P 500','US','Index','USD'),('NIFTY1!','GIFT Nifty Futures','GIFT','Futures','USD'),
    ('NIFTY1!','NSE Nifty Futures','NFO','Futures','INR'),('MNQ1!','Micro E-mini Nasdaq-100 Futures','CME','Futures','USD'),
    ('CL1!','Crude Oil Futures','NYMEX','Commodity futures','USD'),('GOLD1!','Gold Futures','UNVERIFIED','Commodity futures',None),
    ('SILVER1!','Silver Futures','UNVERIFIED','Commodity futures',None),('USDINR','US Dollar / Indian Rupee','FX','Currency','INR'),
    ('BTCUSD','Bitcoin / US Dollar','CRYPTO','Crypto','USD')]


def seeds():
    rows=[]
    def add(category,symbol,name,venue,asset,currency):
        rows.append(dict(id='SEED:'+category+':'+venue+':'+symbol,display_symbol=symbol,
            company_name=name,market_category=category,exchange=venue,asset_type=asset,
            currency=currency,provider=None,instrument_token=None,expiry=None,
            data_status='UNVERIFIED',chart_supported=False,option_supported=False))
    for symbol,name,venue,asset,currency in INDEX:
        if venue=='NSE' and asset=='Index':add('Index',symbol,name,venue,asset,currency)
    for line in INDIAN.splitlines():
        symbol,name=line.split('|');add('Indian Stocks',symbol,name,'NSE/BSE','Equity','INR')
    return rows


DEFAULT_ID='SEED:Indian Stocks:NSE/BSE:CAPLIPOINT'


def supported(row):
    return row.get('market_category')=='Indian Stocks' or (row.get('market_category')=='Index' and row.get('exchange')=='NSE' and row.get('asset_type')=='Index')


class ChartRepository:
    def __init__(self,path):self.path=path
    def connect(self):
        db=sqlite3.connect(self.path,timeout=10);db.row_factory=sqlite3.Row;return db
    def initialize(self,account):
        with self.connect() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS chart_v2_profiles(account TEXT PRIMARY KEY,settings TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS chart_v2_aliases(account TEXT NOT NULL,old_id TEXT NOT NULL,new_id TEXT NOT NULL,PRIMARY KEY(account,old_id));
                CREATE TABLE IF NOT EXISTS chart_v2_watchlist(account TEXT NOT NULL,id TEXT NOT NULL,
                data TEXT NOT NULL,sort_order INTEGER NOT NULL,favourite INTEGER NOT NULL DEFAULT 0,
                removed INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(account,id));''')
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM chart_v2_profiles WHERE account=?',(account,)).fetchone():return
            db.execute('INSERT INTO chart_v2_profiles VALUES (?,?)',(account,json.dumps(dict(
                category='Indian Stocks',selected=DEFAULT_ID,timeframe='30minute',recent=[],indicators=True))))
            for index,row in enumerate(seeds()):
                db.execute('INSERT OR IGNORE INTO chart_v2_watchlist(account,id,data,sort_order) VALUES (?,?,?,?)',
                           (account,row['id'],json.dumps(row),index))
    def state(self,account):
        with self.connect() as db:
            settings=json.loads(db.execute('SELECT settings FROM chart_v2_profiles WHERE account=?',(account,)).fetchone()[0])
            rows=[{**json.loads(r['data']),'favourite':bool(r['favourite'])} for r in db.execute(
                'SELECT * FROM chart_v2_watchlist WHERE account=? AND removed=0 ORDER BY sort_order,id',(account,))]
        # Hide retired markets without deleting saved rows or favourites.
        rows=[r for r in rows if supported(r)]
        ids={r['id'] for r in rows}
        if settings.get('category') not in CATEGORIES:settings['category']='Indian Stocks'
        if settings.get('selected') not in ids:
            settings['selected']=next((r['id'] for r in rows if r['market_category']==settings['category']),None)
        settings['recent']=[i for i in settings.get('recent',[]) if i in ids]
        settings['by_category']={k:v for k,v in settings.get('by_category',{}).items() if k in CATEGORIES and v in ids}
        return dict(settings=settings,instruments=rows,categories=CATEGORIES)
    def item(self,account,key):
        with self.connect() as db:
            alias=db.execute('SELECT new_id FROM chart_v2_aliases WHERE account=? AND old_id=?',(account,key)).fetchone()
            if alias:key=alias[0]
            row=db.execute('SELECT data FROM chart_v2_watchlist WHERE account=? AND id=?',(account,key)).fetchone()
        return json.loads(row[0]) if row else None
    def bind(self,account,old_id,verified):
        """Replace provisional seed identity with verified exchange/provider ID.

        Retain alias and original metadata for reversible identity migration.
        Never reseed a removed instrument or overwrite a user's other stocks.
        """
        if old_id==verified['id']:return
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT * FROM chart_v2_watchlist WHERE account=? AND id=?',(account,old_id)).fetchone()
            if not row:return
            data={**verified,'original_seed':json.loads(row['data'])}
            prior=db.execute('SELECT * FROM chart_v2_watchlist WHERE account=? AND id=?',(account,verified['id'])).fetchone()
            if prior:
                db.execute('UPDATE chart_v2_watchlist SET favourite=?,removed=?,data=? WHERE account=? AND id=?',
                    (max(row['favourite'],prior['favourite']),min(row['removed'],prior['removed']),json.dumps(data),account,verified['id']))
                db.execute('DELETE FROM chart_v2_watchlist WHERE account=? AND id=?',(account,old_id))
            else:
                db.execute('UPDATE chart_v2_watchlist SET id=?,data=? WHERE account=? AND id=?',
                    (verified['id'],json.dumps(data),account,old_id))
            db.execute('INSERT OR REPLACE INTO chart_v2_aliases VALUES (?,?,?)',(account,old_id,verified['id']))
            saved=json.loads(db.execute('SELECT settings FROM chart_v2_profiles WHERE account=?',(account,)).fetchone()[0])
            if saved.get('selected')==old_id:saved['selected']=verified['id']
            saved['recent']=list(dict.fromkeys(verified['id'] if v==old_id else v for v in saved.get('recent',[])))
            saved['by_category']={k:(verified['id'] if v==old_id else v) for k,v in saved.get('by_category',{}).items()}
            db.execute('UPDATE chart_v2_profiles SET settings=? WHERE account=?',(json.dumps(saved),account))
    def update(self,account,action,value):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if action=='settings':
                settings=json.loads(db.execute('SELECT settings FROM chart_v2_profiles WHERE account=?',(account,)).fetchone()[0])
                if value.get('category') not in CATEGORIES or value.get('timeframe') not in {'5minute','15minute','30minute','60minute','day'}:
                    raise ValueError('Invalid chart preference')
                if not db.execute('SELECT 1 FROM chart_v2_watchlist WHERE account=? AND id=? AND removed=0',(account,value.get('selected'))).fetchone():
                    raise ValueError('Select an owned watchlist instrument')
                settings.update({k:value[k] for k in ('category','timeframe','selected')})
                settings['indicators']=value.get('indicators') is True
                settings['scripts']={k:(value.get('scripts',{}).get(k) is True) for k in ('wheel','hull','harmonics')}
                settings['recent']=list(dict.fromkeys([value['selected']]+settings.get('recent',[])))[:12]
                settings.setdefault('by_category',{})[value['category']]=value['selected']
                db.execute('UPDATE chart_v2_profiles SET settings=? WHERE account=?',(json.dumps(settings),account))
            elif action=='add':
                if value.get('provider')!='KITE' or not value.get('instrument_token') or value.get('market_category') not in CATEGORIES:
                    raise ValueError('Verified provider instrument required')
                order=db.execute('SELECT COALESCE(MAX(sort_order),0)+1 FROM chart_v2_watchlist WHERE account=?',(account,)).fetchone()[0]
                db.execute('INSERT INTO chart_v2_watchlist(account,id,data,sort_order) VALUES (?,?,?,?) ON CONFLICT(account,id) DO UPDATE SET removed=0,data=excluded.data',
                           (account,value['id'],json.dumps(value),order))
            elif action in {'remove','favourite','up','down'}:
                row=db.execute('SELECT * FROM chart_v2_watchlist WHERE account=? AND id=? AND removed=0',(account,value['id'])).fetchone()
                if not row:raise ValueError('Owned instrument required')
                if action=='remove':db.execute('UPDATE chart_v2_watchlist SET removed=1 WHERE account=? AND id=?',(account,value['id']))
                elif action=='favourite':db.execute('UPDATE chart_v2_watchlist SET favourite=1-favourite WHERE account=? AND id=?',(account,value['id']))
                else:
                    category=json.loads(row['data'])['market_category']
                    peers=[r for r in db.execute('SELECT * FROM chart_v2_watchlist WHERE account=? AND removed=0 ORDER BY sort_order,id',(account,)) if json.loads(r['data'])['market_category']==category]
                    i=next(i for i,r in enumerate(peers) if r['id']==row['id']);j=i+(-1 if action=='up' else 1)
                    if 0<=j<len(peers):
                        db.execute('UPDATE chart_v2_watchlist SET sort_order=? WHERE account=? AND id=?',(peers[j]['sort_order'],account,row['id']))
                        db.execute('UPDATE chart_v2_watchlist SET sort_order=? WHERE account=? AND id=?',(row['sort_order'],account,peers[j]['id']))
            else:raise ValueError('Unsupported watchlist action')
