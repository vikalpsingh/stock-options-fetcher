"""Local, bounded BANKNIFTY diagnostics. Never retain raw requests or replies."""
from collections import deque
from datetime import datetime, timedelta, timezone
from functools import wraps
import math
import re
import threading
import time
import uuid

_lock = threading.Lock()
_events = {}
_ist = timezone(timedelta(hours=5, minutes=30))
_methods = set("quote ltp historical_data instruments positions orders margins profile get_gtts "
               "basket_order_margins order_margins place_order modify_order cancel_order "
               "order_history order_trades trades".split())


def recent(account):
    with _lock:
        return list(reversed(_events.get(account, ())))


def _contract(row):
    symbol = row.get("tradingsymbol")
    if not isinstance(symbol, str) or not re.fullmatch(r"(BANKNIFTY|NIFTY)\d{2}(?:[A-Z]{3}|[1-9OND]\d{2})\d{4,6}(CE|PE)", symbol):
        return ""
    side = row.get("transaction_type")
    parts = [symbol, side if side in ("BUY", "SELL") else ""]
    for field, label in (("quantity", "qty"), ("price", "limit"), ("filled_quantity", "filled")):
        value = row.get(field)
        if type(value) in (int, float) and math.isfinite(value):
            parts.append(f"{label} {value}")
    return " ".join(parts)


def _summary(name, result):
    if name in ("place_order", "modify_order", "cancel_order"):
        return "Acknowledged · verify fills" if result else "No acknowledgement · reconcile"
    if name in ("orders", "order_history") and isinstance(result, list):
        lines, pending = [], []
        for row in result:
            leg = _contract(row)
            if leg:
                status = row.get("status")
                target = lines if status in ("COMPLETE", "CANCELLED", "REJECTED") else pending
                if target is lines and leg.startswith("NIFTY"):
                    continue
                target.append(leg + " " + (status if status in ("OPEN", "REJECTED", "COMPLETE",
                             "CANCELLED", "TRIGGER PENDING") else "PENDING / UNKNOWN"))
        return f"{len(pending)} pending index options · " + " | ".join((pending + lines[::-1])[:8])
    if isinstance(result, (dict, list)):
        return f"OK · {len(result)} items"
    return "OK" if result is not None else "Empty response"


class Trace:
    def __init__(self, client, account, action, mode):
        self.client = client
        self.account = account
        self.group = uuid.uuid4().hex[:8]
        self.started = time.monotonic()
        self.writes = []
        self.action = action if action in ("scan", "preview", "review", "enter", "monitor",
            "close", "modify", "holdings", "mtm", "pair-review", "pair-submit", "pair-status") else "desk"
        self.mode = "LIVE" if mode == "LIVE" else "PAPER"

    def event(self, method, start, outcome, detail=""):
        try:
            row = dict(at=datetime.now(_ist).strftime("%d %b %H:%M:%S"), group=self.group,
                       action=self.action, mode=self.mode, method=method, detail=detail,
                       result=outcome, ms=round((time.monotonic()-start)*1000))
            with _lock:
                _events.setdefault(self.account, deque(maxlen=300)).append(row)
        except Exception:
            pass  # Diagnostics must never change an order outcome.

    def __getattr__(self, name):
        fn = getattr(self.client, name)
        if name not in _methods or not callable(fn):
            return fn

        def call(*args, **kwargs):
            start = time.monotonic()
            detail = ""
            try:
                detail = _contract(kwargs)
                if name in ("modify_order", "cancel_order", "place_order"):
                    self.writes.append(dict(method=name,dispatch_ms=round((start-self.started)*1000)))
                    self.event(name, start, "Request started", detail)
            except Exception:
                pass
            try:
                result = fn(*args, **kwargs)
            except Exception as exc:
                kind = type(exc).__name__
                self.event(name, start, kind if kind in ("TokenException", "InputException",
                    "OrderException", "MarginException", "PermissionException", "NetworkException",
                    "Timeout", "ConnectionError") else "Request failed", detail)
                raise
            try:
                self.event(name, start, _summary(name, result), detail)
            except Exception:
                self.event(name, start, "Response received", detail)
            return result
        return call


def traced(fn):
    from .index_spec import BANK

    @wraps(fn)
    def run(path, account, action, body, kite, *args, **kwargs):
        if kwargs.get("desk", BANK) != BANK or isinstance(kite, Trace):
            return fn(path, account, action, body, kite, *args, **kwargs)
        if action == "kite-logs":
            return dict(events=recent(account))
        trace = Trace(kite, account, action, body.get("mode"))
        start = time.monotonic()
        try:
            answer = fn(path, account, action, body, trace if kite is not None else None, *args, **kwargs)
        except Exception:
            trace.event("App", start, "Failed · check desk and reconcile before retry")
            raise
        try:
            if kwargs.get("hcredit") and trace.writes:
                answer["broker_timing"] = trace.writes
            selected = answer.get("selected") or {}
            if action == "scan":
                selected = next(iter(answer["ranked"].get("BOTH", [])), {})
            outcome = "Completed"
            if selected and not selected.get("eligible"):
                blocks = " ".join(selected.get("blocks", []))
                reasons = [label for token, label in (
                    ("Outstanding index", "pending order"), ("hedge ownership", "hedge allocation"),
                    ("calendar unverified", "calendar"), ("LIMIT EXCEEDED", "loss limit"),
                    ("Intermediate", "stage risk"), ("Trend conflict", "direction"),
                    ("Combined portfolio", "shared capacity")) if token in blocks]
                outcome = "Blocked · " + (", ".join(reasons) or "see Strategy & orders")
            elif action == "scan" and not selected:
                outcome = "No four-leg candidate"
            elif answer.get("state") in ("OPEN", "CLOSED", "HEDGE_PENDING", "SHORT_PENDING", "EXIT_PENDING"):
                outcome = answer["state"]
            trace.event("App", start, outcome)
        except Exception:
            trace.event("App", start, "Response received")
        return answer
    return run
