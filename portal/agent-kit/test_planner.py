"""Tests for planner.py. No model calls.  Run: python3 test_planner.py"""
import datetime as dt
import json
import os
import random
import sys
import tempfile
import unittest

os.environ["AGENT_DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import planner as p  # noqa: E402

D, DAY = dt.date.fromisoformat, dt.timedelta


def sample():
    with open(p.SAMPLE, encoding="utf-8") as f:
        return json.load(f)


def by_hand(plan):
    """A separate way to plan: hand out stock and arrivals one build at a time, taking each arrival as it is needed."""
    st, today, out = plan["settings"], D(plan["as_of"]), {}
    for part in plan["parts"]:
        inc = []
        for o in plan["orders"]:
            if o["part"] == part["no"]:
                d = D(o["confirmed"] or o["due"])
                inc.append((today + DAY(st["slip"]) if d < today else d, o["qty"]))
        inc.sort()
        stock, last = part["on_hand"], None
        for b in sorted(plan["builds"], key=lambda b: b["start"]):
            need = b["units"] * part["uses"].get(b["product"], 0)
            if not need:
                continue
            while stock < need and inc:
                last, q = inc.pop(0)
                stock += q
            if stock < need:
                last = max(today + DAY(part["lead"]), last or today)
            stock -= need
            out[part["no"], b["id"]] = last
    return out


class Planning(unittest.TestCase):
    def same(self, plan):
        got = {(x["no"], b): c["when"] for x in p.compute(plan)["parts"] for b, c in x["cells"].items()}
        self.assertEqual(got, by_hand(plan))

    def test_sample_and_shuffled_plans_match_a_separate_calculation(self):
        self.same(sample())
        rnd = random.Random(7)
        for _ in range(25):
            plan = sample()
            for b in plan["builds"]:
                b["start"] = (D(b["start"]) + DAY(rnd.randint(-20, 30))).isoformat()
            for o in rnd.sample(plan["orders"], 60):
                o["confirmed"] = rnd.choice(["", (D(o["due"]) + DAY(rnd.randint(-40, 40))).isoformat()])
            for x in rnd.sample(plan["parts"], 40):
                x["on_hand"] = rnd.randint(0, 40)
            self.same(plan)

    def test_sample_findings(self):
        r = p.compute(sample())
        self.assertEqual({b["id"]: b["days"] for b in r["builds"] if b["days"]},
                         {"B-103": 15, "B-104": 5, "B-105": 16, "B-106": 8, "B-107": 5, "B-110": 2})
        todo = {f["desc"]: f["todo"] for f in r["fixes"]}
        self.assertEqual(todo["Vibration isolator 750 lb"], "Order 24 by Jan 22 (30 day lead time)")

    def test_a_suggested_start_works(self):
        plan = sample()
        for bid, s in p.suggest(plan, p.compute(plan)).items():
            after = {b["id"]: b["days"] for b in p.compute(plan, moves={bid: s["start"].isoformat()})["builds"]}
            self.assertEqual(after[bid], 0)


class Loading(unittest.TestCase):
    def load(self, name, text, plan=None):
        plan = plan or p.empty_plan()
        return plan, p.load_files([(name, text.encode())], plan)

    def test_download_loads_back_to_the_same_plan(self):
        plan, back = sample(), p.empty_plan()
        with open(p.xlsx(plan), "rb") as f:
            p.load_files([("plan.xlsx", f.read())], back)
        back["as_of"] = plan["as_of"]
        self.assertEqual(p.compute(back)["builds"], p.compute(plan)["builds"])

    def test_separate_erp_style_exports(self):
        plan, _ = self.load("jobs.csv", "Job,Parent Item,Units,Start Date\nJ1,SKID,2,01/20/2027\n")
        self.assertEqual(p.compute(plan)["builds"][0]["status"], "none")      # never "ready" without a parts list
        self.load("stock.csv", "Item,Item Description,Qty On Hand,Lead Time\nA-1,Bracket,1,10\n", plan)
        self.load("bom.csv", "Parent Item,Component,Qty Per\nSKID,A-1,3\nSKID,B-2,1\n", plan)
        _, rep = self.load("po.csv", "PO,PO Line,Vendor Name,Item,Ordered,Received,Due Date,Promise Date\n"
                           '88,1,Acme,A-1,"1,010",1000,1/5/2027,\n88,2,Acme,B-2,5,5,1/5/2027,\n88,3,Acme,B-2,2,0,not a date,\n', plan)
        self.assertEqual([(o["line"], o["qty"], o["due"]) for o in plan["orders"]], [("1", 10, "2027-01-05")])
        self.assertEqual((rep[0]["rows"], rep[0]["skipped"]), (1, 1))
        self.assertEqual({x["no"]: x["uses"] for x in plan["parts"]}, {"A-1": {"SKID": 3}, "B-2": {"SKID": 1}})
        self.assertTrue(any("no lead time" in c for c in p.checks(plan)))

    def test_fresh_export_keeps_dates_from_vendor_emails(self):
        plan = sample()
        o = next(o for o in plan["orders"] if o["po"] == "PO-7291" and o["line"] == "2")
        p.apply_change(plan, {**o, "says": "date", "ships": [{"qty": 10, "date": "2027-02-05"}, {"qty": 10, "date": "2027-02-12"}]})
        new = p.keep_dates(plan["orders"], [{"po": "PO-7291", "line": "2", "part": o["part"], "vendor": "K", "qty": 20, "due": "2027-02-02", "confirmed": ""}])
        self.assertEqual([(x["qty"], x["confirmed"]) for x in new], [(10, "2027-02-05"), (10, "2027-02-12")])

    def test_export_control_marking_stops_the_load(self):
        with self.assertRaises(ValueError):
            self.load("po.csv", "PO,Item,Qty,Due Date\n1,ITAR controlled valve,2,1/5/2027\n")


class Updates(unittest.TestCase):
    today = D("2026-12-28")

    def change(self, **kw):
        return {"po": "PO-7291", "line": "2", "part": "", "says": "date", "quote": "ten on Feb 5", "note": "", "ships": [], **kw}

    def test_part_of_a_line_keeps_the_rest_unconfirmed(self):
        plan = sample()
        c = p.match(plan, self.change(ships=[{"qty": 10, "date": "2027-02-05", "basis": "arrives"}]), "We can do ten on Feb 5.", self.today, "Keystone Latch")
        self.assertEqual(c["status"], "waiting")
        self.assertIn("10 of 20 still have no new date", c["flags"][0])
        p.apply_change(plan, c)
        self.assertEqual([(o["qty"], o["confirmed"]) for o in plan["orders"] if p.line_key(o) == p.line_key(c)], [(10, "2027-02-05"), (10, "")])

    def test_ship_date_adds_transit(self):
        c = p.match(sample(), self.change(ships=[{"qty": 0, "date": "2027-02-05", "basis": "ships"}]), "ten on Feb 5", self.today)
        self.assertEqual(c["ships"], [{"qty": 20, "date": "2027-02-08", "ships": True}])

    def test_doubtful_changes_are_flagged(self):
        plan = sample()
        self.assertEqual(p.match(plan, self.change(po="PO-1"), "ten on Feb 5", self.today)["status"], "unmatched")
        c = p.match(plan, self.change(quote="made up", ships=[{"qty": 99, "date": "2026-02-05", "basis": "arrives"}]), "ten on Feb 5", self.today, "Oxbow Foundry")
        self.assertEqual(len(c["flags"]), 4)      # quote, wrong vendor, past date, too many

    def test_cancelled_line_leaves_the_plan(self):
        plan = sample()
        n = len(plan["orders"])
        p.apply_change(plan, self.change(part="230-0196", says="cancelled"))
        self.assertEqual(len(plan["orders"]), n - 1)


if __name__ == "__main__":
    unittest.main()
