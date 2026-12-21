"""Durable Kite entry barrier shared by stock options and CNC sales."""
import json
import logging
import os
import secrets
from contextlib import closing
from hashlib import sha256

from income_cash_repository import Repository

LOG = logging.getLogger(__name__)


def identity(kite):
    uid = kite.profile().get("user_id")
    if not uid:
        raise PermissionError("Missing broker identity")
    return sha256(uid.encode()).hexdigest()


def monitored(path,kite):
    # Do not alter other accounts or standalone strategies. A CE entry itself
    # requires a healthy heartbeat from this same registry.
    if not os.getenv("CE_INCOME_PROFILES","").strip():
        return False
    account = identity(kite)
    with closing(Repository(path).connect()) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ce_watch'").fetchone():
            return False
        return bool(db.execute("SELECT 1 FROM ce_watch WHERE scope LIKE ?",("%:"+account,)).fetchone())


def pending_record(repo, account):
    with closing(repo.connect()) as db:
        db.execute("CREATE TABLE IF NOT EXISTS income_cash_pending(profile TEXT PRIMARY KEY,payload TEXT)")
        row = db.execute("SELECT payload FROM income_cash_pending WHERE profile=?", (account,)).fetchone()
        return json.loads(row[0]) if row else None


def reconcile(repo, account, orders, positions):
    """Only terminal, exactly matched orders with reconciled fills release the barrier."""
    with closing(repo.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT payload FROM income_cash_pending WHERE profile=?", (account,)).fetchone()
        if not row:
            return "CLEAR"
        record = json.loads(row[0])
        snap = record["snapshot"]
        if not snap.get("barrier"):
            return "INCOME PENDING"
        if snap.get("preparing"):
            return "PREPARING"
        oid = record.get("order_id")
        matches = [o for o in orders if (oid and str(o.get("order_id")) == str(oid))
                   or (not oid and snap.get("tag") and o.get("tag")==snap["tag"])]
        if len(matches) != 1:
            return "UNKNOWN"
        o = matches[0]
        if (not o.get("order_id") or o["tradingsymbol"] != snap["symbol"]
                or o["exchange"] != snap["exchange"] or o["product"] != snap["product"]
                or o["transaction_type"] != "SELL" or int(o["quantity"]) != snap["quantity"]
                or (snap.get("tag") and snap["tag"] != o.get("tag"))):
            return "UNKNOWN"
        filled = int(o["filled_quantity"])
        status = o["status"]
        if not 0 <= filled <= snap["quantity"]:
            return "UNKNOWN"
        if status not in ("COMPLETE", "CANCELLED", "REJECTED"):
            return "PARTIAL" if filled else "PENDING"
        if (status=="COMPLETE" and filled!=snap["quantity"]) or (status=="REJECTED" and filled):
            return "UNKNOWN"
        if filled:
            net = sum(int(p["quantity"]) for p in positions if p["tradingsymbol"]==snap["symbol"]
                      and p["product"]==snap["product"] and p["exchange"]==snap["exchange"])
            if net != snap["baseline"] - filled:
                return "AWAITING POSITION"
        db.execute("DELETE FROM income_cash_pending WHERE profile=?", (account,))
        LOG.info("Kite reservation reconciled status=%s",status)
        return status


def barrier(path, kite, order, send, *, validate=None, expected=None):
    """Commit before network I/O. Only pre-send validation failures can unwind locally."""
    repo = Repository(path)
    if not expected and not os.getenv("CE_INCOME_PROFILES","").strip():
        if validate:
            validate()
        return send()
    account = identity(kite)
    if expected and expected != account:
        raise PermissionError("Broker account changed")
    if not expected:
        if not monitored(path,kite):
            if validate:
                validate()
            return send()
        if order["exchange"]=="NFO":
            # Preserve risk-reducing sales of existing long legs.
            long_qty = sum(int(p["quantity"]) for p in kite.positions()["net"]
                if p["tradingsymbol"]==order["tradingsymbol"] and p["product"]==order["product"]
                and p["exchange"]=="NFO")
            if long_qty >= int(order["quantity"]):
                return send()
    old = pending_record(repo,account)
    if old and old["snapshot"].get("barrier"):
        reconcile(repo,account,kite.orders(),kite.positions()["net"])
    nonce = secrets.token_hex(12)
    snap = dict(barrier=nonce,preparing=True,symbol=order["tradingsymbol"],quantity=int(order["quantity"]),
                exchange=order["exchange"],product=order["product"],tag=None,baseline=0)
    repo.reserve_submission(account,{},snap)
    try:
        orders = kite.orders()
        positions = kite.positions()["net"]
        snap["baseline"] = sum(int(p["quantity"]) for p in positions
            if p["tradingsymbol"]==snap["symbol"] and p["product"]==snap["product"]
            and p["exchange"]==snap["exchange"])
        if snap["exchange"]=="NFO" and (snap["baseline"] < 0 or any(
                o["tradingsymbol"]==snap["symbol"] and o["transaction_type"]=="SELL"
                and o["status"] not in ("CANCELLED","REJECTED","COMPLETE") for o in orders)):
            raise PermissionError("Existing or working sale on this contract")
        if validate:
            validate()
        if identity(kite) != account:
            raise PermissionError("Broker account changed")
        snap["preparing"] = False
        # Only a unique, server-issued OPT-NCOME tag can recover a lost response.
        if expected:
            snap["tag"] = order["tag"]
        with closing(repo.connect()) as db, db:
            changed = db.execute("UPDATE income_cash_pending SET payload=? WHERE profile=? AND payload LIKE ?",
                                 (json.dumps(dict(snapshot=snap,review={})),account,"%"+nonce+"%"))
            if changed.rowcount != 1:
                raise PermissionError("Reservation ownership changed")
    except Exception:
        with closing(repo.connect()) as db, db:
            db.execute("DELETE FROM income_cash_pending WHERE profile=? AND payload LIKE ?",
                       (account,"%"+nonce+"%"))
        LOG.warning("Kite entry blocked before submission")
        raise
    try:
        oid = send()
        if not isinstance(oid,(str,int)) or not oid:
            raise RuntimeError("Unknown order response")
        with closing(repo.connect()) as db, db:
            db.execute("UPDATE income_cash_pending SET payload=? WHERE profile=? AND payload LIKE ?",
                       (json.dumps(dict(snapshot=snap,review={},order_id=str(oid))),account,"%"+nonce+"%"))
        LOG.info("Kite order acknowledged, awaiting reconciliation")
        return oid
    except Exception:
        LOG.warning("Kite submission uncertain, reservation retained")
        raise PermissionError("Unknown submission. Reconcile in Orders before retrying.") from None


def reserve_income(repo,kite,profile,account,review,snapshot,instruments,clock):
    """Recheck cash after winning the account lock, including competing fills."""
    if identity(kite)!=account:
        raise PermissionError("Kite account changed")
    key = secrets.token_hex(16)
    repo.reserve_submission(account,dict(review,reservation_key=key),snapshot)
    try:
        if monitored(repo.path,kite):
            from income_cash_service import review_selected
            fresh,_ = review_selected(kite,profile,repo.path,instruments(kite,"NFO"),instruments(kite,"NSE"),
                                      review["candidate_id"],clock(),reserved_key=key)
            if any(fresh[k]!=snapshot[k] for k in ("symbol","quantity","expiry","strike","limit_price")):
                raise PermissionError("Reviewed put terms changed")
    except Exception:
        with closing(repo.connect()) as db, db:
            db.execute("DELETE FROM income_cash_pending WHERE profile=? AND payload LIKE ?",
                       (account,"%"+key+"%"))
        raise
