#!/usr/bin/env python3
"""The money tracker: a Stripe agent for the Calstead portal. Runs on the agent's own computer.

It reads the business's Stripe account: sales, refunds, disputes, the balance and payouts.
The only thing it can change is a refund, and only like this: the agent PROPOSES a refund in
chat, it waits under Needs you, and Stripe is called only when a signed-in person presses
Approve in the portal (one refund per approval, with an idempotency key so a double click
can't refund twice). It never charges, cancels, pays out or changes settings.

What leaves this computer:
  - to the Calstead portal, once every 15 minutes: today's NUMBER of sales and of refunds/disputes
    (report_counts). No amounts, names or emails.
  - to Claude, only when someone asks in chat: the totals and sales the question needs, with
    buyer emails shortened (ja***@gmail.com).
Dollar amounts reach the portal page live, straight from this computer through the chat tunnel.

Settings (environment variables, e.g. in ~/.money.env):
  STRIPE_KEY          the Stripe key the business owner made and pasted here (a restricted rk_ key with
                      Read on Balance, Charges, Checkout Sessions, Disputes, Payouts and Write on Refunds,
                      or a full key). STRIPE_READ_KEY is the older name and still works.
  MONEY_REFUNDS       optional, "1" offers refunds (proposed in chat, run on Approve). Off by default.
  MONEY_TZ            optional, default America/Chicago (what "today" means)
  MONEY_COSTS         optional, JSON of monthly costs in dollars, like {"Orgo computer": 29, "Buttondown Basic": 9},
                      or a path to a .json file with the same; used for margins and break-even
  MONEY_PRODUCTS      optional, JSON like {"playbook": "Playbook"}: names for Payment Link metadata "product"
  PORTAL_URL, PORTAL_PUBLISHABLE_KEY, PORTAL_AGENT_KEY   for the daily counts (same as other agents)

Use it:
  python3 stripe_money.py --check     test the key and print a summary (amounts stay on screen)
  python3 stripe_money.py --report    send today's counts to the portal (cron, every 15 minutes)
  AGENT_TOOLS=/root/stripe_money.py   lets chat_server.py answer money questions and show the Money panel
  AGENT_ACTIONS=/root/stripe_money.py approve() runs an approved refund from Needs you
"""
import argparse
import base64
import datetime as dt
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    from zoneinfo import ZoneInfo
except ImportError:   # pragma: no cover
    ZoneInfo = None

API = os.environ.get("STRIPE_API_BASE", "https://api.stripe.com").rstrip("/")
DEFAULT_PRODUCTS = {"playbook": "Playbook", "bundle": "Bundle", "season": "Season alerts"}
MAX_PAGES = 20


class StripeError(Exception):
    pass


def _key():
    k = os.environ.get("STRIPE_KEY") or os.environ.get("STRIPE_READ_KEY", "")
    if not k:
        raise StripeError("No Stripe key is set on this computer yet (STRIPE_KEY).")
    return k


def refunds_allowed():
    # Off unless turned on: InternSignal sales are final (Gabe, Dec 18), so refunds aren't offered.
    return os.environ.get("MONEY_REFUNDS", "") in ("1", "true", "yes")


def _get(path, params=None, post=None, idempotency=None):
    q = urllib.parse.urlencode(params or {}, doseq=True)
    headers = {"Authorization": "Basic " + base64.b64encode((_key() + ":").encode()).decode(),
               "Stripe-Version": os.environ.get("STRIPE_VERSION", "2025-03-31.basil")}
    if idempotency:
        headers["Idempotency-Key"] = idempotency
    req = urllib.request.Request(f"{API}{path}{'?' + q if q else ''}", method="POST" if post is not None else "GET",
                                 data=urllib.parse.urlencode(post).encode() if post is not None else None, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode()).get("error", {}).get("message", "")
        except Exception:
            msg = ""
        if e.code == 401:
            raise StripeError("Stripe didn't accept the key. Make a new restricted key and paste it again.") from None
        if e.code == 403:
            what = {"checkout": "Checkout Sessions", "balance_transactions": "Balance", "balance": "Balance"}.get(path.split("/")[2], path.split("/")[2].title())
            raise StripeError(f"The key isn't allowed to read {what}. Give it Read access to {what} in Stripe.") from None
        raise StripeError(f"Stripe error {e.code}: {msg}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise StripeError(f"Couldn't reach Stripe: {e}") from None


def _list(path, params):
    """Every item of a Stripe list, newest first (capped)."""
    out, after = [], None
    for _ in range(MAX_PAGES):
        p = dict(params, limit=100)
        if after:
            p["starting_after"] = after
        page = _get(path, p)
        out += page.get("data", [])
        if not page.get("has_more") or not page.get("data"):
            break
        after = page["data"][-1]["id"]
    return out


# ---------- time ----------
def tz():
    name = os.environ.get("MONEY_TZ", "America/Chicago")
    return ZoneInfo(name) if ZoneInfo else dt.timezone.utc


def now():
    return dt.datetime.now(tz())


def period(name="today", start=None, end=None):
    """(label, start, end) as aware datetimes for a named period or YYYY-MM-DD dates."""
    n = now()
    day0 = n.replace(hour=0, minute=0, second=0, microsecond=0)
    if start:
        s = dt.datetime.combine(dt.date.fromisoformat(start), dt.time(), tz())
        e = dt.datetime.combine(dt.date.fromisoformat(end), dt.time(), tz()) + dt.timedelta(days=1) if end else n
        return f"{start} to {end or 'now'}", s, e
    if name == "yesterday":
        return "yesterday", day0 - dt.timedelta(days=1), day0
    if name == "7d":
        return "the last 7 days", day0 - dt.timedelta(days=6), n
    if name == "30d":
        return "the last 30 days", day0 - dt.timedelta(days=29), n
    if name == "month":
        return n.strftime("%B so far"), day0.replace(day=1), n
    if name == "last_month":
        first = day0.replace(day=1)
        prev = (first - dt.timedelta(days=1)).replace(day=1)
        return prev.strftime("%B"), prev, first
    if name == "year":
        return n.strftime("%Y so far"), day0.replace(month=1, day=1), n
    if name == "all":
        return "all time", dt.datetime(2020, 1, 1, tzinfo=tz()), n
    return "today", day0, n


def _ts(d):
    return int(d.timestamp())


# ---------- reading ----------
def products():
    names = dict(DEFAULT_PRODUCTS)
    try:
        names.update(json.loads(os.environ.get("MONEY_PRODUCTS", "{}")))
    except json.JSONDecodeError:
        pass
    return names


def mask(email):
    if not email or "@" not in email:
        return ""
    user, dom = email.split("@", 1)
    return (user[:2] + "***@" + dom) if len(user) > 2 else ("***@" + dom)


def money(cents, cur="usd"):
    sign = "-" if cents < 0 else ""
    v = abs(cents) / 100
    s = f"{v:,.2f}".replace(".00", "") if v >= 1000 else f"{v:,.2f}"
    return f"{sign}${s}" if cur.lower() == "usd" else f"{sign}{s} {cur.upper()}"


def sales(start, end):
    """Completed checkouts in [start, end), newest first."""
    names = products()
    out = []
    for s in _list("/v1/checkout/sessions", {"status": "complete", "created[gte]": _ts(start), "created[lt]": _ts(end)}):
        if s.get("payment_status") not in ("paid", "no_payment_required"):
            continue
        key = (s.get("metadata") or {}).get("product", "")
        out.append({"id": s["id"], "at": s["created"], "product": names.get(key, key.title() or "Other"),
                    "amount": s.get("amount_total") or 0, "subtotal": s.get("amount_subtotal") or 0,
                    "tax": (s.get("total_details") or {}).get("amount_tax") or 0, "currency": s.get("currency", "usd"),
                    "buyer": mask((s.get("customer_details") or {}).get("email", ""))})
    return out


def fees_and_refunds(start, end):
    fee = refunds = count = 0
    for t in _list("/v1/balance_transactions", {"created[gte]": _ts(start), "created[lt]": _ts(end)}):
        fee += t.get("fee") or 0
        if t.get("type") in ("refund", "payment_refund"):
            refunds += -(t.get("amount") or 0)
            count += 1
    return fee, refunds, count


def summary(name="today", start=None, end=None):
    label, s, e = period(name, start, end)
    rows = sales(s, e)
    by = {}
    for r in rows:
        b = by.setdefault(r["product"], {"count": 0, "amount": 0})
        b["count"] += 1
        b["amount"] += r["subtotal"]
    out = {"period": label, "from": s.isoformat(), "to": e.isoformat(), "sales": len(rows),
           "gross": sum(r["amount"] for r in rows), "before_tax": sum(r["subtotal"] for r in rows),
           "tax": sum(r["tax"] for r in rows), "by_product": by}
    try:
        out["stripe_fees"], out["refunded"], out["refunds"] = fees_and_refunds(s, e)
        out["net_after_fees_and_refunds"] = out["before_tax"] - out["stripe_fees"] - out["refunded"]
    except StripeError as err:
        out["fees_note"] = str(err)
    return out


def balance():
    b = _get("/v1/balance")
    pick = lambda xs: sum(x.get("amount", 0) for x in xs if x.get("currency") == "usd")   # noqa: E731
    return {"available": pick(b.get("available", [])), "pending": pick(b.get("pending", []))}


def payouts(limit=5):
    return [{"amount": p["amount"], "status": p["status"],
             "arrives": dt.datetime.fromtimestamp(p["arrival_date"], tz()).strftime("%b %-d")}
            for p in _get("/v1/payouts", {"limit": max(1, min(int(limit), 20))}).get("data", [])]


def disputes(start, end):
    return [{"amount": d["amount"], "status": d["status"], "reason": d.get("reason", ""),
             "at": dt.datetime.fromtimestamp(d["created"], tz()).strftime("%b %-d")}
            for d in _list("/v1/disputes", {"created[gte]": _ts(start), "created[lt]": _ts(end)})]


# ---------- refunds: proposed in chat, run only when a person approves under Needs you ----------
def _store():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import agent_store
    return agent_store


def propose_refund(session_id, amount_cents=None, reason=""):
    if not refunds_allowed():
        return "Refunds are turned off for this agent."
    if not str(session_id).startswith("cs_"):
        return "Give the sale's id (cs_...), from recent_sales."
    s = _get(f"/v1/checkout/sessions/{urllib.parse.quote(session_id)}")
    pi = s.get("payment_intent")
    total = s.get("amount_total") or 0
    if not pi or s.get("payment_status") != "paid":
        return "That sale has no completed payment to refund."
    amount = int(amount_cents or total)
    if amount <= 0 or amount > total:
        return f"The refund must be between 1 cent and the sale total ({money(total)})."
    product = products().get((s.get("metadata") or {}).get("product", ""), "a sale")
    buyer = mask((s.get("customer_details") or {}).get("email", ""))
    when = _when(s["created"])
    title = f"Refund {money(amount)} for {product} ({buyer}, {when})"
    body = (f"Refund {money(amount)} of {money(total)} for {product}, bought {when} by {buyer}.\n"
            f"Reason: {reason or 'not given'}\n\nApproving sends this refund through Stripe right away. It can't be undone. "
            "InternSignal's terms say all sales are final, so only approve an exception you mean to make.")
    _store().add_need("refund", title, body, {"session": session_id, "payment_intent": pi, "amount": amount})
    return f"Proposed. It is waiting under Needs you for approval: {title}. Nothing has been refunded yet."


def approve(item, body):
    """Called by chat_server when a signed-in person presses Approve under Needs you."""
    if item.get("kind") != "refund":
        raise ValueError("The money tracker only approves refunds.")
    if not refunds_allowed():
        raise ValueError("Refunds are turned off for this agent.")
    d = item["data"]
    r = _get("/v1/refunds", post={"payment_intent": d["payment_intent"], "amount": int(d["amount"]),
                                  "metadata[approved_in]": "calstead portal", "metadata[need_id]": item["id"]},
             idempotency="calstead-refund-" + item["id"])
    return f"Refunded {money(r.get('amount', d['amount']))} ({r.get('status', 'pending')})."


# ---------- margins ----------
STRIPE_PCT, STRIPE_FIXED, TAX_PCT = 0.029, 30, 0.005   # card fee 2.9% + 30c, Stripe Tax 0.5%, on the amount charged


def costs():
    raw = os.environ.get("MONEY_COSTS", "")
    try:
        if raw and os.path.exists(os.path.expanduser(raw)):
            raw = open(os.path.expanduser(raw)).read()
        return {str(k): float(v) for k, v in json.loads(raw or "{}").items()}
    except (ValueError, OSError):
        return {}


def kept_per_sale(price_cents, sales_tax=0.06):
    """What one sale leaves after Stripe's card fee and Stripe Tax (sales tax itself is passed on to the state)."""
    charged = price_cents * (1 + sales_tax)
    return round(price_cents - charged * (STRIPE_PCT + TAX_PCT) - STRIPE_FIXED)


def margin(name="month"):
    c = costs()
    monthly = round(sum(c.values()) * 100)
    m = summary(name)
    kept = m.get("net_after_fees_and_refunds", m["before_tax"])
    per = {p: kept_per_sale(v["amount"] // max(v["count"], 1)) for p, v in m["by_product"].items()}
    avg = round(sum(per.get(p, 0) * v["count"] for p, v in m["by_product"].items()) / m["sales"]) if m["sales"] else None
    return {"period": m["period"], "sales": m["sales"], "kept_after_stripe": kept, "monthly_costs": monthly,
            "cost_lines": c, "profit_after_costs": kept - monthly, "kept_per_sale_by_product": per,
            "break_even_sales_per_month": (-(-monthly // avg) if avg else None),
            "note": "Costs are the fixed monthly list on this computer; sales tax is passed on to the state, not kept."}


# ---------- the portal's daily counts ----------
def report_today():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from report_counts import report
    _, s, e = period("today")
    n = len(sales(s, e))
    by = {}
    for k, f in (("Dispute", lambda: len(disputes(s, e))), ("Refund", lambda: fees_and_refunds(s, e)[2])):
        try:
            by[k] = f()
        except StripeError:   # a key without that permission still reports sales
            pass
    by = {k: v for k, v in by.items() if v}
    return report(done=n, caught=sum(by.values()), by_type=by, day=s.date())


# ---------- the chat: tools and the live panel (used by chat_server.py via AGENT_TOOLS) ----------
BRIEF = ("You are the business's money tracker. You can READ its Stripe account (sales, refunds, disputes, balance, "
         "payouts) and nothing else: you cannot charge, refund, cancel or move money. InternSignal sales are final: "
         "never suggest or offer refunds. "
         "Use the money tools for every number; never guess or reuse old numbers. Amounts are in cents in tool "
         "results: show them as dollars. 'Today' means the business's time zone (" + os.environ.get("MONEY_TZ", "America/Chicago") +
         "). Buyer emails are shortened on purpose: don't try to recover them.")

TOOLS = [
    {"name": "money_summary",
     "description": "Sales totals from Stripe for a period: number of sales, gross, before tax, tax, Stripe fees, refunds, net, and a split by product.",
     "input_schema": {"type": "object", "properties": {
         "period": {"type": "string", "enum": ["today", "yesterday", "7d", "30d", "month", "last_month", "year", "all"]},
         "start": {"type": "string", "description": "YYYY-MM-DD, instead of period"},
         "end": {"type": "string", "description": "YYYY-MM-DD, inclusive"}}}},
    {"name": "recent_sales",
     "description": "The latest completed sales, newest first: when, product, amount, shortened buyer email.",
     "input_schema": {"type": "object", "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 50},
                                                       "period": {"type": "string", "enum": ["today", "7d", "30d", "month", "all"]}}}},
    {"name": "balance_and_payouts",
     "description": "Stripe balance (available and pending) and the latest payouts to the bank.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "margin",
     "description": "Profit after Stripe fees, refunds and the business's fixed monthly costs, what each sale keeps, and how many sales a month break even.",
     "input_schema": {"type": "object", "properties": {"period": {"type": "string", "enum": ["month", "last_month", "30d"]}}}},
    {"name": "propose_refund",
     "description": "Propose refunding one sale. It does NOT refund: it puts the refund under Needs you, and Stripe is called only if a person approves it there. Use only when the person in chat asks for a refund. Get the cs_ id from recent_sales.",
     "input_schema": {"type": "object", "properties": {
         "session_id": {"type": "string", "description": "the sale's id, cs_..."},
         "amount_cents": {"type": "integer", "description": "omit for a full refund"},
         "reason": {"type": "string"}}, "required": ["session_id"]}},
    {"name": "disputes",
     "description": "Chargebacks/disputes opened in a period.",
     "input_schema": {"type": "object", "properties": {"period": {"type": "string", "enum": ["7d", "30d", "month", "year", "all"]}}}},
]
if not refunds_allowed():
    TOOLS = [t for t in TOOLS if t["name"] != "propose_refund"]
STATUS = {"money_summary": "Checking Stripe…", "recent_sales": "Checking Stripe…",
          "balance_and_payouts": "Checking your balance…", "margin": "Working out margins…", "disputes": "Checking disputes…"}


def _when(ts):
    return dt.datetime.fromtimestamp(ts, tz()).strftime("%b %-d, %-I:%M %p")


def run(name, args):
    """Answer one tool call. Returns text for the model."""
    try:
        if name == "money_summary":
            return json.dumps(summary(args.get("period") or "today", args.get("start"), args.get("end")))
        if name == "recent_sales":
            _, s, e = period(args.get("period") or "30d")
            rows = sales(s, e)[: int(args.get("limit") or 10)]
            return json.dumps([{**r, "at": _when(r["at"])} for r in rows]) if rows else "No sales in that period."
        if name == "propose_refund":
            return propose_refund(args.get("session_id", ""), args.get("amount_cents"), args.get("reason", ""))
        if name == "margin":
            return json.dumps(margin(args.get("period") or "month"))
        if name == "balance_and_payouts":
            return json.dumps({**balance(), "payouts": payouts()})
        if name == "disputes":
            _, s, e = period(args.get("period") or "30d")
            return json.dumps(disputes(s, e)) or "[]"
    except StripeError as err:
        return f"Couldn't read Stripe: {err}"
    return "unknown tool"


_cache = {"at": 0, "data": None}
_lock = threading.Lock()


def panel():
    """The Money panel on the agent's page in the portal (sent live to the signed-in person, never stored by Calstead)."""
    with _lock:
        if _cache["data"] and time.time() - _cache["at"] < 60:
            return _cache["data"]
        try:
            n = now()
            day0 = n.replace(hour=0, minute=0, second=0, microsecond=0)
            month = sales(min(day0.replace(day=1), day0 - dt.timedelta(days=6)), n)
            pick = lambda since: [r for r in month if r["at"] >= _ts(since)]   # noqa: E731
            stat = lambda rows, label, sub: {"value": money(sum(r["amount"] for r in rows)), "label": label,   # noqa: E731
                                             "sub": f"{len(rows)} sale{'s' if len(rows) != 1 else ''}" + sub}
            stats = [stat(pick(day0), "today", ""), stat(pick(day0 - dt.timedelta(days=6)), "last 7 days", ""),
                     stat(pick(day0.replace(day=1)), n.strftime("in %B"), "")]
            if costs():
                try:
                    mg = margin("month")
                    stats.append({"value": money(mg["profit_after_costs"]), "label": "kept in " + n.strftime("%B"),
                                  "sub": f"after fees and {money(mg['monthly_costs'])}/mo costs"})
                except StripeError:
                    pass
            try:
                b = balance()
                stats.append({"value": money(b["available"]), "label": "available in Stripe", "sub": money(b["pending"]) + " on the way"})
            except StripeError:
                pass
            data = {"title": "Money", "hide_counts": True, "stats": stats,
                    "rows": [{"when": _when(r["at"]), "what": r["product"], "amount": money(r["amount"]), "who": r["buyer"]} for r in month[:8]],
                    "empty": "No sales yet this month.",
                    "note": "Read-only and live from Stripe on this agent's computer. Calstead stores only the number of sales each day."}
        except StripeError as err:
            data = {"title": "Money", "hide_counts": True, "error": str(err)}
        _cache.update(at=time.time(), data=data)
        return data


def _main():
    ap = argparse.ArgumentParser(description="Read-only Stripe money tracker.")
    ap.add_argument("--check", action="store_true", help="test the key and print today's and this month's totals")
    ap.add_argument("--report", action="store_true", help="send today's sale counts to the portal")
    a = ap.parse_args()
    try:
        if a.report:
            print(time.strftime("%Y-%m-%d %H:%M:%S"), "money: reported", report_today(), flush=True)
        else:
            print(json.dumps({"today": summary("today"), "month": summary("month"), "balance": balance()}, indent=2))
    except StripeError as err:
        sys.exit(f"money: {err}")


if __name__ == "__main__":
    _main()
