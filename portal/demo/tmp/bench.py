"""python3 bench.py NAME steel|draw FILE...   One read, no portal report. Writes NAME.txt."""
import base64, collections, io, json, os, sys, urllib.request
name, kind, files = sys.argv[1], sys.argv[2], sys.argv[3:]
os.environ.pop("PORTAL_AGENT_KEY", None)
os.environ["AGENT_DATA_DIR"] = os.path.abspath("d-" + name)
sys.path.insert(0, os.getcwd())
models, real = collections.Counter(), urllib.request.urlopen
class R(io.BytesIO):
    pass
def spy(req, *a, **k):
    with real(req, *a, **k) as r:
        body = r.read()
    try:
        m = json.loads(body); models[f"{m.get('model')} {m.get('stop_reason')}"] += 1
    except Exception:
        pass
    return R(body)
urllib.request.urlopen = spy
import drawing_reader as d
if kind == "steel":
    import bid_reader as b
sent = [{"name": os.path.basename(p), "data": base64.b64encode(open(p, "rb").read()).decode()} for p in files]
code, o = d.start({"files": sent, "commercial": True}, {"e": "bench"}, worker=lambda r: None)
rid = o["read"]["id"]
(b._read_bid if kind == "steel" else d._read_package)(rid)
r = d.get_read(rid); res = r.get("result") or {}; u = d.USAGE
cost = u.get("input_tokens", 0) * 4e-6 + u.get("output_tokens", 0) * 2e-5
with open(name + ".txt", "w") as f:
    p = lambda *a: print(*a, file=f)
    p(name, r["status"], r.get("error", ""), r.get("seconds"), "s", dict(u), f"${cost:.2f}", dict(models))
    if kind == "steel":
        t = res.get("totals", {}); p({k: v for k, v in t.items() if not isinstance(v, (list, dict))})
        p("DUE", json.dumps(res.get("bid") or res.get("info") or {})[:300])
    for x in res.get("fields", []):
        p("F", x["key"], "=", x.get("value"), "|", x.get("status"))
    for x in res.get("bom_check", []):
        p("B", x if isinstance(x, str) else json.dumps(x))
    for x in res.get("questions", []):
        p("Q", " / ".join(str(v) for k, v in x.items() if k not in ("box", "answer", "id", "sheet") and v))
