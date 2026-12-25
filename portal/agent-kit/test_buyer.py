"""Tests for buyer.py and won_order.py. No model calls.  Run: python3 test_buyer.py"""
import datetime as dt
import itertools
import os
import random
import sys
import tempfile
import unittest

os.environ["AGENT_DATA_DIR"] = tempfile.mkdtemp()
os.environ["CREW_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import buyer as b  # noqa: E402
import planner  # noqa: E402
import won_order as w  # noqa: E402

ME = {"e": "a@b.example"}


def get(path):
    return b.handle("GET", path, {}, ME)


def post(path, **data):
    return b.handle("POST", path, data, ME)


class WonOrder(unittest.TestCase):
    def setUp(self):
        x = w.sample()
        self.x, self.d = x, w.draft(x["job"], x["setups"]["shop"]["places"], x["stock"])

    def test_order_email_never_rounds_a_price(self):
        self.assertEqual([b.per_lb(p) for p in (.66, .645, .7, 1, .6125)], ["0.66", "0.645", "0.70", "1.00", "0.6125"])

    def test_weights_by_hand(self):
        s = {x["id"]: x for x in self.d["steel"]}
        self.assertEqual(s["1-4-IN-A572-GR-50"]["lb"], round(4 * 96 * 288 * .25 * .2836))
        self.assertEqual(s["10-GA-A1011-SS-GR-50"]["net"], round(48 * 11.98 * 87.44 * .135 * .2836))
        for x in s.values():
            self.assertGreaterEqual(x["lb"], x["net"])

    def test_sheets_hold_the_parts(self):
        self.assertEqual(w.sheets_needed([(10, 10, 4)], 20.25, 20.25), 1)
        self.assertEqual(w.sheets_needed([(10, 10, 5)], 20.25, 20.25), 2)
        self.assertEqual(w.sheets_needed([(10, 10, 4)], 20, 20), 4)       # no room for the gap between parts
        self.assertIsNone(w.sheets_needed([(10, 30, 1)], 20, 20))

    def test_one_shop_sends_out_only_what_it_cant_do(self):
        r = {x["desc"]: x for x in self.d["routing"]}
        self.assertEqual([s["at"] for s in r["Side rail"]["steps"]], ["Our shop", "Outside bending", "Our shop"])
        self.assertEqual([s["out"] for s in r["Side rail"]["steps"]], [False, True, False])
        self.assertIn("14 ft bend", r["Side rail"]["why"])
        self.assertEqual({s["at"] for s in r["End member"]["steps"]}, {"Our shop"})
        self.assertEqual([s["at"] for s in r["Finished frame"]["steps"]], ["Our shop", "Outside powder coat"])

    def test_several_plants_is_the_same_thing_with_more_places(self):
        r = {x["desc"]: x for x in w.draft(self.x["job"], self.x["setups"]["plants"]["places"], self.x["stock"])["routing"]}
        self.assertEqual([s["at"] for s in r["Side rail"]["steps"]], ["Plant 1", "Plant 2", "Plant 3"])
        self.assertEqual([s["at"] for s in r["End member"]["steps"]], ["Plant 1", "Plant 1", "Plant 3"])
        self.assertFalse(any(s["out"] for x in r.values() for s in x["steps"]))
        self.assertTrue(r["Control panel bracket"]["hold"])

    def test_bend_force(self):
        drain = {"no": "D1", "desc": "Trench drain body", "per": 1, "grade": "304", "gauge": "12 ga", "thick": 0.1094, "w": 17.94, "l": 120, "steps": ["laser", "brake"]}
        self.assertAlmostEqual(w.bend_tons(drain), 575 * 0.1094 ** 2 / 0.8752 * 1.5 * 10, places=6)       # by hand: 118
        self.assertAlmostEqual(w.bend_tons({"thick": 0.25, "grade": "A36", "l": 120}), 575 * 0.0625 / 2 * 10, places=6)
        self.assertEqual(w.bend_tons({"thick": 0.25, "grade": "A36", "l": 120, "bend": 24}) * 5, w.bend_tons({"thick": 0.25, "grade": "A36", "l": 120}))
        self.assertGreater(w.bend_tons({"thick": 0.25, "grade": "A572 GR 50", "l": 120}), w.bend_tons({"thick": 0.25, "grade": "A36", "l": 120}))
        shop = {"name": "Our shop", "kind": "shop", "machines": {"laser": {"width": 84, "length": 162}, "weld": {},
                "brake": [{"name": "485 ton", "tons": 485}, {"name": "60 ton", "tons": 60}, {"name": "150 ton", "tons": 150}]}}
        step = w.routing({"units": 8, "parts": [drain]}, [shop])[0]["steps"][1]
        self.assertEqual((step["at"], step["on"], step["tons"]), ("Our shop", "150 ton", 118))             # skips the 60, doesn't tie up the 485
        shop["machines"]["brake"] = {"tons": 60}
        self.assertEqual(w.can(shop, "brake", drain), "about 118 tons to bend, the brake is 60 tons")
        self.assertEqual(w.can(shop, "brake", {**drain, "bend": 36}), "")

    def test_stainless_and_aluminum_weigh_what_they_should(self):
        job = {"units": 1, "parts": [{"no": "a", "per": 1, "grade": g, "gauge": "1/4 in", "thick": 0.25, "w": 48, "l": 96, "steps": []} for g in ("304 stainless", "5052 aluminum", "A36")]}
        self.assertEqual({x["grade"]: x["lb"] for x in w.steel_list(job, [[48, 96]])}, {"304 stainless": 334, "5052 aluminum": 113, "A36": 327})

    def test_nobody_can_do_it(self):
        x = w.sample()
        x["job"]["parts"][0]["l"] = 220
        r = w.routing(x["job"], x["setups"]["shop"]["places"])[0]
        self.assertEqual(r["steps"][1]["at"], "")


class Buying(unittest.TestCase):
    def cheapest(self, s):
        """A separate way to find the best price: try every supplier for every line."""
        now, need = dt.date.fromisoformat(s["as_of"]), dt.date.fromisoformat(s["order"]["need"])
        ok = [q for q in s["quotes"] if now + dt.timedelta(q["lead"]) <= need and q["valid"] >= s["as_of"]]
        best = None
        for mix in itertools.product(ok, repeat=len(s["order"]["steel"])):
            try:
                c = sum(q["prices"][x["id"]] * x["lb"] for q, x in zip(mix, s["order"]["steel"])) + sum({q["supplier"]: q["freight"] for q in mix}.values())
            except KeyError:
                continue
            best = c if best is None else min(best, c)
        return best

    def test_best_mix_matches_trying_everything(self):
        rnd = random.Random(3)
        for n in range(60):
            s = b.sample_day("buy")
            if n:
                for q in s["quotes"]:
                    q["lead"], q["freight"] = rnd.choice([5, 13, 14]), rnd.choice([0, 150, 900])
                    q["prices"] = {x["id"]: round(rnd.uniform(.5, .8), 2) for x in s["order"]["steel"] if rnd.random() > .2}
            got, want = b.compare(s), self.cheapest(s)
            if want is None:
                self.assertIsNone(got["total"])
                self.assertEqual(got["orders"], [])
            else:
                self.assertAlmostEqual(got["total"], want, 1)
                self.assertAlmostEqual(sum(o["total"] for o in got["orders"]), got["total"], 1)
                self.assertEqual(sorted(x["id"] for o in got["orders"] for x in o["lines"]), sorted(x["id"] for x in s["order"]["steel"]))

    def test_cheap_but_late_or_expired_is_left_out(self):
        s = b.sample_day("buy")
        names = lambda: [o["supplier"] for o in b.compare(s)["orders"]]
        self.assertNotIn("Kettle River Metals", names())
        self.assertIn("Harrow Steel Supply", names())
        s["as_of"] = "2027-01-29"
        self.assertNotIn("Harrow Steel Supply", names())

    def test_nothing_is_ordered_without_a_person(self):
        post("/load", sample=True)
        self.assertEqual(b.load()["orders"], [])
        code = post("/sent", supplier="Harrow Steel Supply")[1]
        self.assertEqual(code, 400)
        self.assertEqual(post("/approve", supplier="Kettle River Metals")[1], 400)
        self.assertEqual(post("/approve", supplier="Harrow Steel Supply")[2]["state"]["placed"][0]["state"], "approved")
        self.assertEqual(post("/approve", supplier="Harrow Steel Supply")[1], 400)
        self.assertEqual(post("/sent", supplier="Harrow Steel Supply")[2]["state"]["placed"][0]["state"], "ask")

    def test_late_steel_gets_a_message(self):
        s = b.chase(b.sample_day("chase"))
        st = {o["supplier"]: o for o in s}
        self.assertEqual((st["Harrow Steel Supply"]["state"], st["Tallgrass Steel"]["state"], st["Tallgrass Steel"]["days"]), ("in", "late", 3))
        self.assertIn("3 days late", st["Tallgrass Steel"]["message"])


class Counting(unittest.TestCase):
    def test_every_part_is_somewhere(self):
        rnd = random.Random(5)
        for n in range(80):
            s = b.sample_day(rnd.choice(["count", "ship"]), rnd.choice(["shop", "plants"]))
            if n:
                for t in s["trucks"]:
                    t["got_on"] = rnd.choice(["", "2027-02-17"])
                    for x in t["lines"]:
                        x["got"] = rnd.randint(0, x["sent"]) if t["got_on"] else None
            for p in b.count(s)[0]:
                self.assertEqual(sum(p["at"].values()) + p["road"] + p["missing"] + p["used"], p["made"], p["desc"])

    def test_two_rails_missing_then_a_truck_is_counted_in(self):
        parts, trucks = b.count(b.sample_day("count"))
        rail = parts[0]
        self.assertEqual((rail["missing"], rail["at"]["Our shop"]), (2, 22))
        short = [t for t in trucks if t["state"] == "short"]
        self.assertEqual([t["slip"] for t in short], ["OB-3307"])
        self.assertIn("missing 2 side rails", short[0]["message"])
        post("/load", sample=True)
        post("/day", day="count", setup="plants")
        self.assertEqual(post("/receive", slip="PS-1049", counts={"NT-70453": "x"})[1], 400)
        self.assertEqual(post("/receive", slip="PS-1049", counts={"NT-70453": "32"})[1], 200)
        self.assertEqual(post("/receive", slip="PS-1049", counts={"NT-70453": "32"})[1], 400)


    def test_the_samples_never_count_a_part_twice(self):
        for setup in ("shop", "plants"):
            for day in ("buy", "chase", "count", "ship"):
                self.assertFalse([p["desc"] for p in b.count(b.sample_day(day, setup))[0] if p["bad"]], (setup, day))

    def test_how_many_have_we_shipped(self):
        for setup in ("shop", "plants"):
            f = b.count(b.sample_day("ship", setup))[0][-1]
            self.assertEqual((f["desc"], f["made"], f["shipped"], f["road"]), ("Finished frame", 12, 6, 6))

    def test_steel_is_counted_at_the_dock(self):
        post("/load", sample=True)
        post("/approve", supplier="Tallgrass Steel")
        self.assertEqual(post("/arrive", supplier="Tallgrass Steel", counts={"10-GA-A1011-SS-GR-50": 2})[1], 400)
        post("/sent", supplier="Tallgrass Steel")
        o = post("/arrive", supplier="Tallgrass Steel", counts={"10-GA-A1011-SS-GR-50": 2})[2]["state"]["placed"][0]
        self.assertEqual(o["state"], "short")
        self.assertIn("1 sheet short", o["message"])


class Mail(unittest.TestCase):
    def read(self, text, **over):
        s = b.sample_day("buy")
        r = {"kind": "quote", "company": "New Mill", "slip": "", "ship_from": "", "ship_to": "", "date": "2027-01-26", "valid": "2027-01-30", "lead_days": 7, "freight": 0,
             "lines": [{"item": "1-4-IN-A572-GR-50", "qty": 4, "price": 58, "unit": "cwt", "quote": "1/4 A572-50 58.00/cwt"}], "other": [], **over}
        return s, b.check_mail(s, r, text)

    def test_quote_by_the_hundredweight(self):
        s, m = self.read("1/4  A572-50\n58.00/cwt delivered")
        self.assertEqual((m["status"], m["lines"][0]["price"], m["lines"][0]["flags"]), ("waiting", .58, []))
        b.accept(s, m)
        self.assertIn("New Mill", [o["supplier"] for o in b.compare(s)["orders"]])

    def test_made_up_words_and_bad_prices_are_refused(self):
        self.assertEqual(self.read("no such line")[1]["status"], "unusable")
        _, m = self.read("1/4 A572-50 58.00/cwt", lines=[{"item": "1-4-IN-A572-GR-50", "qty": 4, "price": 58, "unit": "lb", "quote": "1/4 A572-50 58.00/cwt"}])
        self.assertEqual(m["status"], "unusable")
        self.assertEqual(self.read("1/4 A572-50 58.00/cwt", lead_days=-1)[1]["status"], "unusable")

    def test_packing_slip(self):
        line = {"item": "NT-70452", "qty": 24, "price": -1, "unit": "", "quote": "24 pcs NT-70452"}
        s, m = self.read("24 pcs NT-70452", kind="packing slip", slip="PS-9", ship_from="Our shop", ship_to="Outside bending", lines=[line])
        self.assertEqual(m["status"], "waiting")
        b.accept(s, m)
        self.assertEqual(s["trucks"][-1]["lines"], [{"part": "NT-70452", "sent": 24, "got": None}])
        self.assertEqual(self.read("24 pcs NT-70452", kind="packing slip", slip="PS-9", ship_from="Omaha", ship_to="Plant 3", lines=[line])[1]["status"], "unusable")


class HandOff(unittest.TestCase):
    def test_planner_hands_the_steel_list_to_the_buyer(self):
        post("/clear")
        self.assertIsNone(get("/state")[2]["handoff"])
        go = lambda path, **d: planner.handle("POST", path, d, ME)
        self.assertEqual(go("/won/handoff")[1], 400)
        go("/won", sample=True)
        self.assertTrue(go("/won/handoff")[2]["won"]["handed"])
        self.assertEqual(get("/state")[2]["handoff"]["no"], "NT-70450")
        s = post("/load", handoff=True)[2]["state"]
        self.assertTrue(s["sample"])
        self.assertEqual(len(s["order"]["steel"]), 5)


if __name__ == "__main__":
    unittest.main()
