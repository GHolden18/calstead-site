"""Tests for buyer.py and won_order.py. No model calls.  Run: python3 test_buyer.py"""
import datetime as dt
import itertools
import os
import random
import shutil
import sys
import tempfile
import unittest

os.environ["AGENT_DATA_DIR"] = tempfile.mkdtemp()
os.environ["CREW_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import buyer as b  # noqa: E402
import steel_plan as sp  # noqa: E402
import steel_watch as sw  # noqa: E402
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
        s = b.sample_day(over.pop("on", "buy"))
        r = {"kind": "quote", "company": "New Mill", "slip": "", "ship_from": "", "ship_to": "", "date": "2027-01-26", "valid": "2027-01-30", "arrives": "", "arrives_quote": "", "lead_days": 7, "freight": 0,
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
        s, m = self.read("24 pcs NT-70452", on="count", kind="packing slip", slip="PS-9", ship_from="Our shop", ship_to="Outside bending", lines=[line])
        self.assertEqual(m["status"], "waiting")
        b.accept(s, m)
        self.assertEqual(s["trucks"][-1]["lines"], [{"part": "NT-70452", "sent": 24, "got": None}])
        self.assertEqual(self.read("24 pcs NT-70452", kind="packing slip", slip="PS-9", ship_from="Omaha", ship_to="Plant 3", lines=[line])[1]["status"], "unusable")


    def test_freight_nobody_stated_is_not_free(self):
        s, m = self.read("1/4 A572-50 58.00/cwt", freight=-1, lines=[{"item": "1-4-IN-A572-GR-50", "qty": 4, "price": 58, "unit": "cwt", "quote": "1/4 A572-50 58.00/cwt"}])
        b.accept(s, m)
        o = next(o for o in b.compare(s)["orders"] if o["supplier"] == "New Mill")
        self.assertTrue(o["no_freight"])
        self.assertIn("didn't state freight", b.po_text(s, o))
        self.assertNotIn("Freight $", b.po_text(s, o))

    def test_delivery_date(self):
        say = dict(on="chase", kind="delivery date", company="Tallgrass Steel, Inc.", lines=[], arrives="2027-02-06", arrives_quote="will land Feb 6")
        s, m = self.read("Your sheet will land Feb 6.", **say)
        self.assertEqual((m["status"], m["company"]), ("waiting", "Tallgrass Steel"))
        b.accept(s, m)
        self.assertEqual({o["supplier"]: o["state"] for o in b.chase(s)}["Tallgrass Steel"], "ok")
        for bad in ({"arrives": ""}, {"arrives_quote": "Feb 7"}, {"company": "Somebody Else"}, {"company": "Harrow Steel Supply"}):      # Harrow's already arrived
            self.assertEqual(self.read("Your sheet will land Feb 6.", **{**say, **bad})[1]["status"], "unusable", bad)


JOB = {"job": {"no": "J-1", "name": "Test", "need": (dt.date.today() + dt.timedelta(20)).isoformat()}, "vendors": "Coater, Coater, Our shop",
       "steel": "Steel\tSize\tPieces\tPounds\n1/4 in A36\t48 x 96\t2\t\n10 ga 304\t48 x 120\t1\t\nHSS 4x4x1/4\t20 ft\t6\t1,464", "parts": "A-1, Bracket, 10\nA-2, Plate, 4"}


class OwnJob(unittest.TestCase):
    def setUp(self):
        post("/clear")
        shutil.rmtree(b.WATCH, ignore_errors=True)

    def quote(self, name="Mill A", price=.5, valid=5, **over):
        s = b.load()
        b.accept(s, {"kind": "quote", "company": name, "freight": 100, "lead": 5, "valid": (dt.date.today() + dt.timedelta(valid)).isoformat(), "other": [],
                     "lines": [{"item": x["id"], "price": price, "flags": []} for x in s["order"]["steel"]], **over})
        b.save(s)

    def test_a_pasted_list(self):
        code, r = post("/load", **JOB)[1:]
        self.assertEqual(code, 200, r)
        o = r["state"]["order"]
        self.assertEqual([x["lb"] for x in o["steel"]], [round(2 * 48 * 96 * .25 * .2836), round(48 * 120 * .1406 * .29), 1464])
        self.assertEqual([p["name"] for p in o["places"]], ["Our shop", "Coater"])
        self.assertFalse(r["state"]["sample"])
        self.assertIn("6 x HSS 4x4x1/4, 20 ft (about 1,464 lb)", r["state"]["ask"])

    def test_bad_lists_say_which_line(self):
        for bad, words in (({"steel": "1/4 in A36, 48 x 96, two"}, "Steel line 1"), ({"steel": "HSS 4x4x1/4, 20 ft, 6"}, "total pounds"), ({"steel": ""}, "Paste the steel"),
                           ({"steel": "10 ga 5052 aluminum, 48 x 96, 1"}, "total pounds"), ({"parts": "A-1, x, 1\nA1, y, 2"}, "listed twice"), ({"job": {"no": "J"}}, "day the steel"),
                           ({"steel": "ITAR 1/4 in A36, 48 x 96, 1"}, "export-control"), ({"steel": "1/4 in A36, 48 x 96, 1\n1/4 in A36, 48 x 96, 1"}, "listed twice")):
            _, code, r = post("/load", **{**JOB, **bad})
            self.assertEqual(code, 400, bad)
            self.assertIn(words, r["error"])
        self.assertIsNone(b.load())

    def test_thickness(self):
        self.assertEqual([b.thickness(x) for x in ("1/4 in A36", "1-1/4 in A36", "1 1/4 in", "3/8", "0.25 in", "1 in A36", "10 ga A1011", "10 ga 304", "10 ga 5052 aluminum", "HSS 4x4x1/4", "W8x31", "2x2 angle")],
                         [.25, 1.25, 1.25, .375, .25, 1, .1345, .1406, None, None, None, None])

    def test_from_quote_to_the_last_part_home(self):
        post("/load", **JOB)
        self.quote()
        self.quote("Mill B", .6)
        o = get("/state")[2]["state"]["buy"]["orders"][0]
        self.assertEqual(o["supplier"], "Mill A")
        self.assertEqual(post("/approve", supplier="Mill A", total=o["total"] - 5)[1], 400)          # price moved while they looked
        self.assertEqual(post("/approve", supplier="Mill A", total=o["total"])[1], 200)
        self.assertEqual(post("/unapprove", supplier="Mill A")[2]["state"]["placed"], [])
        post("/approve", supplier="Mill A", total=o["total"])
        self.assertEqual(post("/promise", supplier="Mill A", date="2030-01-01")[1], 400)
        self.assertEqual(post("/sent", supplier="Mill A")[2]["state"]["placed"][0]["state"], "ask")
        self.assertEqual(post("/unapprove", supplier="Mill A")[1], 400)
        late = (dt.date.today() + dt.timedelta(23)).isoformat()
        got = post("/promise", supplier="Mill A", date=late)[2]["state"]
        self.assertEqual((got["placed"][0]["state"], got["placed"][0]["days"]), ("late", 3))
        self.assertEqual([x["text"] for x in got["todo"]], ["Mill A's steel is late."])
        ids = [x["id"] for x in got["order"]["steel"]]
        self.assertEqual(post("/arrive", supplier="Mill A", counts=dict(zip(ids, (2, 1, 5))))[2]["state"]["placed"][0]["state"], "short")
        self.assertEqual(post("/arrive", supplier="Mill A", counts=dict(zip(ids, (0, 0, 1))))[2]["state"]["placed"][0]["state"], "in")
        self.assertEqual(post("/arrive", supplier="Mill A", counts=dict(zip(ids, (0, 0, 1))))[1], 400)
        trip = {"from": "Our shop", "to": "Coater"}
        self.assertEqual(post("/ship", **trip, counts={"A-1": 10})[1], 400)                            # none are made yet
        post("/made", counts={"A-1": "10", "A-2": "4"})
        self.assertEqual(post("/ship", **trip, counts={"A-1": 11})[1], 400)
        self.assertEqual(post("/ship", **trip, counts={"A-1": "", "A-2": 0})[1], 400)
        t = post("/ship", **trip, counts={"A-1": "10"})[2]["state"]["trucks"][0]
        self.assertEqual((t["slip"], t["state"]), ("PS-1001", "road"))
        self.assertEqual(post("/made", counts={"A-1": 9})[1], 400)
        post("/receive", slip="PS-1001", counts={"A-1": 10})
        self.assertEqual(post("/ship", **{"from": "Coater", "to": "Our shop"}, counts={"A-1": 10})[2]["state"]["trucks"][0]["slip"], "PS-1002")
        p = post("/receive", slip="PS-1002", counts={"A-1": 8})[2]["state"]
        self.assertEqual((p["parts"][0]["missing"], p["parts"][0]["at"]["Our shop"], p["trucks"][0]["state"]), (2, 8, "short"))
        p = post("/receive", slip="PS-1002", counts={"A-1": 2})[2]["state"]                            # the two turn up
        self.assertEqual((p["parts"][0]["missing"], p["parts"][0]["at"]["Our shop"]), (0, 10))
        self.assertEqual(post("/receive", slip="PS-1002", counts={"A-1": 1})[1], 400)
        self.assertEqual(post("/ship", **{"from": "Our shop", "to": "Mars"}, counts={"A-1": 1})[1], 400)

    def test_price_history_outlives_the_job_and_skips_samples(self):
        post("/load", **JOB)
        self.quote()
        self.quote(price=.55)
        self.assertEqual(len(b.quote_log()), 3)                                                          # same day: replaced
        post("/clear")
        post("/load", **JOB)
        self.assertEqual(get("/state")[2]["state"]["trend"][0]["suppliers"], [{"supplier": "Mill A", "points": [[dt.date.today().isoformat(), .55]]}])
        post("/load", sample=True)
        self.quote("Sample Mill")
        self.assertNotIn("Sample Mill", [x["supplier"] for x in b.quote_log()])
        steel = get("/state")[2]["state"]["trend"][0]["suppliers"]
        self.assertEqual({x["supplier"]: len(x["points"]) for x in steel}["Bluestem Plate"], 13)
        self.assertEqual(steel[0]["points"][-1], ["2027-01-26", .7])                                    # ends on today's quote

    def test_quotes_about_to_run_out(self):
        post("/load", **JOB)
        self.quote("Mill A", valid=1)
        self.quote("Mill B", valid=-1)
        self.assertEqual([x["text"].split(". ")[0] for x in b.todo(b.load())][0], "Mill A's quote runs out tomorrow.")
        self.assertIn("Mill B's quote ran out", b.todo(b.load())[1]["text"])


class Watch(unittest.TestCase):
    BLS = {"status": "REQUEST_SUCCEEDED", "Results": {"series": [{"seriesID": "WPU1017", "data": [
        {"year": "2026", "period": "M11", "value": "110.0"}, {"year": "2026", "period": "M10", "value": "100.0"}, {"year": "2025", "period": "M13", "value": "9"},
        {"year": "2025", "period": "M12", "value": "-"}, {"year": "2025", "period": "M11", "value": "88.0"}]}]}}
    NEWS = {"results": [{"title": "Certain Steel Pipe From Japan", "publication_date": "2026-12-02", "html_url": "https://www.federalregister.gov/d/3", "type": "Notice"},
                        {"title": "Adjusting Imports of Steel", "publication_date": "2026-12-01", "html_url": "https://www.federalregister.gov/d/1", "type": "Notice"},
                        {"title": "Adjusting Imports of Steel", "publication_date": "2026-12-01", "html_url": "javascript:alert(1)", "type": "Notice"},
                        {"title": "Fish", "publication_date": "2026-12-01", "html_url": "https://www.federalregister.gov/d/2", "type": "Notice"}]}

    def test_index(self):
        x = sw.index(self.BLS)[0]
        self.assertEqual((x["month"], x["value"], x["month_change"], x["year_change"], len(x["points"])), ("2026-11", 110, 10, 25, 3))
        self.assertRaises(ValueError, sw.index, {"status": "REQUEST_NOT_PROCESSED", "message": ["limit"]})

    def test_a_source_that_fails_keeps_its_last_answer(self):
        real = sw._get
        try:
            sw._get = lambda url, body=None: self.BLS if "bls" in url else self.NEWS
            one = sw.check(None, dt.date(2026, 12, 20))
            self.assertEqual((len(one["index"]), [n["url"][-1] for n in one["news"]], one["problems"]), (1, ["1"], []))

            def down(url, body=None):
                raise OSError("no")
            sw._get = down
            two = sw.check(one, dt.date(2026, 12, 21))
            self.assertEqual((two["index"], two["news"]), (one["index"], one["news"]))
            self.assertIn("2026-12-20", two["problems"][0])
            calls = []
            sw._get = lambda url, body=None: calls.append(url) or (self.BLS if "bls" in url else self.NEWS)
            shutil.rmtree(b.WATCH, ignore_errors=True)
            b.run_watch()                                                                                # the very first morning
            b.run_watch(force=True)
            b.run_watch()
            self.assertEqual(len(calls), 2)                                                              # one check, not three
        finally:
            sw._get = real


class SteelPlan(unittest.TestCase):
    def setUp(self):
        post("/clear")
        post("/plan/clear")

    def plan(self, **kw):
        p = {**sp.empty(), "as_of": "2027-01-26", "counted": "2027-01-26", "steel": [
            {"id": "a", "name": "1/4 in A36", "stock": 1000, "lead": 4, "booked": {}, "used": {}, "own": {}}], **kw}
        return p

    def deal(self, **kw):
        return {"id": "d", "supplier": "Harrow", "kind": "fixed", "take": True, "start": "2027-01-01", "end": "2027-06-30", "lines": [{"steel": "a", "lb": 5000, "used": 0, "price": .66}], **kw}

    def test_quarters(self):
        self.assertEqual([sp.quarter(dt.date(2026, m, 1)) for m in (1, 3, 4, 9, 10, 12)], ["2026Q1", "2026Q1", "2026Q2", "2026Q3", "2026Q4", "2026Q4"])
        self.assertEqual(sp.span("2026Q4"), (dt.date(2026, 10, 1), dt.date(2026, 12, 31)))
        self.assertEqual((sp.shift("2026Q4", 1), sp.shift("2027Q1", -1), sp.shift("2027Q1", -4)), ("2027Q1", "2026Q4", "2026Q1"))
        t = sp.periods(self.plan(as_of="2026-12-31"))
        self.assertEqual([(x["q"], x["days"]) for x in t], [("2026Q4", 1), ("2027Q1", 90)])

    def test_from_adds_up(self):
        for x in sp.view(sp.sample())["steel"]:
            self.assertEqual(sum(f["lb"] for f in x["from"]), sum(c["agreed"] for c in x["quarters"]), x["name"])
        two = self.plan(deals=[self.deal(lines=[{"steel": "a", "lb": 500, "used": 0, "price": .66}]), self.deal(id="e", supplier="Tallgrass")])
        two["steel"][0]["booked"] = {"2027Q1": 3000}
        self.assertEqual({f["deal"]: f["lb"] for f in sp.view(two)["steel"][0]["from"]}, {"d": 500, "e": 1500})      # 3,000 less 1,000 in stock

    def test_sample_by_hand(self):
        v = {x["name"]: x for x in sp.view(sp.sample())["steel"]}
        a, z = v["1/4 in A572 GR 50"]["quarters"]
        # 62,000 booked beats 75,000 x 65/90 days. 6,000 in stock, so 56,000 of the 100,000 agreed, which leaves 44,000 for Q2's 75,000.
        self.assertEqual((a["need"], a["stock"], a["agreed"], a["short"]), (62000, 6000, 56000, 0))
        self.assertEqual((z["need"], z["booked"], z["expected"], z["agreed"], z["short"]), (75000, 30000, 45000, 44000, 31000))
        self.assertEqual(v["1/4 in A572 GR 50"]["runs_out"], dt.date(2027, 4, 1) + dt.timedelta(53))       # 44/75 of 91 days
        self.assertEqual(v["1/4 in A572 GR 50"]["order_by"], dt.date(2027, 3, 15))                          # ten weeks before that
        c = sp.view(sp.sample())["choice"]
        self.assertEqual((c["lb"], c["lock"], c["wait"], c["move"], c["even"]), (40000, 27420, 29020, 1451, -5.5))
        self.assertEqual([x["left"] for x in sp.view(sp.sample())["deals"][2]["path"]], [26000, 24000, 19500, 10500])      # 3/8 in: 6,500 less 2,000 in stock, then 9,000

    def test_nothing_is_lost_or_counted_twice(self):
        rnd = random.Random(4)
        for _ in range(300):
            p = self.plan(as_of=(dt.date(2026, 1, 1) + dt.timedelta(rnd.randrange(700))).isoformat())
            qs, back = [t["q"] for t in sp.periods(p)], sp.past(p)
            now = sp.today(p)
            p["steel"] = [{"id": i, "name": i, "stock": rnd.randrange(5000), "lead": rnd.randrange(12), "booked": {q: rnd.randrange(9000) for q in qs},
                           "used": {q: rnd.randrange(9000) for q in back if rnd.random() < .7}, "own": {q: rnd.randrange(9000) for q in qs if rnd.random() < .2}} for i in "ab"]
            p["deals"] = [self.deal(id=f"d{k}", start=(now + dt.timedelta(rnd.randrange(-90, 90))).isoformat(), end=(now + dt.timedelta(rnd.randrange(91, 300))).isoformat(),
                                    lines=[{"steel": i, "lb": 9000, "used": rnd.randrange(9000), "price": .6} for i in "ab"]) for k in range(rnd.randrange(3))]
            p["releases"] = [{"id": "r", "deal": d["id"], "supplier": "x", "steel": "a", "lb": 1, "by": now.isoformat(), "price": .6, "job": "", "text": "", "status": "sent"} for d in p["deals"] if sp.left(p, d, "a")]
            rows, use, byq = sp.cover(p)
            self.assertEqual(sum(byq.values()), sum(use.values()))
            for x in rows:
                for c in x["quarters"]:
                    self.assertEqual(c["need"], c["stock"] + c["coming"] + c["agreed"] + c["short"])
                    self.assertGreaterEqual(min(c[k] for k in ("need", "booked", "expected", "stock", "coming", "agreed", "short")), 0)
                    self.assertGreaterEqual(c["need"], c["booked"])
                self.assertLessEqual(sum(c["stock"] for c in x["quarters"]), x["stock"])
                self.assertEqual(sum(c["agreed"] for c in x["quarters"]), sum(v for (d, i), v in use.items() if i == x["id"]))
            for (d, i), v in use.items():
                self.assertLessEqual(v, sp.left(p, next(k for k in p["deals"] if k["id"] == d), i))
            sp.view(p)

    def test_a_typed_number_beats_past_use_but_not_booked_jobs(self):
        p = self.plan()
        p["steel"][0].update(booked={"2027Q2": 500}, used={"2026Q4": 9000}, own={"2027Q2": 2000})
        self.assertEqual(sp.cover(p)[0][0]["quarters"][1]["need"], 2000)
        p["steel"][0]["own"]["2027Q2"] = 100
        self.assertEqual(sp.cover(p)[0][0]["quarters"][1]["need"], 500)

    def test_an_agreement_covers_only_the_days_it_runs(self):
        p = self.plan(deals=[self.deal(start="2027-01-01", end="2027-05-15")])
        p["steel"][0].update(stock=0, booked={"2027Q2": 910})
        c = sp.cover(p)[0][0]["quarters"][1]
        self.assertEqual((c["agreed"], c["short"]), (450, 460))                       # 45 of 91 days

    def test_steel_you_have_to_take_shows_its_cost(self):
        for take, words in ((True, "have to take it"), (False, "don't have to")):
            v = sp.view(self.plan(deals=[self.deal(take=take)]))
            self.assertEqual((v["deals"][0]["spare"], v["deals"][0]["state"]), (5000, "spare"))
            self.assertTrue(any(words in t["text"] for t in v["todo"]), v["todo"])
        self.assertEqual(sp.view(self.plan(deals=[self.deal(end="2027-12-31")]))["deals"][0]["spare"], 0)      # still has time

    def test_market_index_since_the_agreement_started(self):
        m = {"index": [{"points": [["2026-10", 100.0], ["2027-01", 90.0]]}]}
        self.assertEqual(sp.view(self.plan(deals=[self.deal(start="2026-10-05")]), m)["deals"][0]["index_change"], -10.0)
        self.assertIsNone(sp.view(self.plan(deals=[self.deal()]), m)["deals"][0]["index_change"])
        self.assertIsNone(sp.view(self.plan(deals=[self.deal()]), None)["deals"][0]["index_change"])

    def test_release_moves_steel_from_agreement_to_road_to_stock(self):
        post("/plan/sample")
        find = lambda: (lambda pl: (next(x for x in pl["steel"] if x["id"] == "quarter"), pl["deals"][0]["lines"][0], pl))(get("/state")[2]["plan"])
        x, n, pl = find()
        short = x["short"]
        code, r = post("/plan/release", deal="harrow", steel="quarter", lb="10,000", by="2027-02-20")[1:]
        self.assertEqual(code, 200, r)
        x, n, pl = find()
        self.assertEqual((n["left"], x["coming"], x["short"], x["stock"]), (90000, 10000, short, 6000))      # moved, not made up
        rid = pl["releases"][0]["id"]
        self.assertIn("10,000 lb at $0.66/lb", pl["releases"][0]["message"])
        self.assertEqual(post("/plan/release/step", id=rid, to="in")[1], 400)
        post("/plan/release/step", id=rid, to="sent")
        self.assertEqual(post("/plan/release/step", id=rid, to="undo")[1], 400)
        post("/plan/release/step", id=rid, to="in")
        x, n, pl = find()
        self.assertEqual((n["left"], x["coming"], x["short"], x["stock"]), (90000, 0, short, 16000))
        for bad in ({"lb": 90001, "by": "2027-02-20"}, {"lb": 5, "by": "2027-01-01"}, {"lb": 5, "by": "2027-07-02"}, {"lb": -5, "by": "2027-02-20"}, {"lb": "nan", "by": "2027-02-20"}):
            self.assertEqual(post("/plan/release", deal="harrow", steel="quarter", **bad)[1], 400, bad)

    def test_a_job_takes_from_stock_and_agreements_first(self):
        s = post("/load", sample=True)[2]["state"]
        self.assertEqual(len(s["can_cover"]), 5)
        j = post("/cover", on=True)[2]
        self.assertEqual((j["state"]["buy"]["lines"], j["state"]["buy"]["orders"], j["state"]["buy"]["lb"]), ([], [], 0))
        self.assertEqual(sum(sum(x["lb"] for x in c["sources"]) for c in j["state"]["covered"].values()), sum(x["lb"] for x in s["order"]["steel"]))
        self.assertTrue(all(r["job"] == "NT-70450" for r in j["plan"]["releases"]))
        a = j["state"]["covered"]["1-4-IN-A572-GR-50"]["sources"]                       # four 1,960 lb sheets, 6,000 lb in stock: three from stock, one released
        self.assertEqual([(x["pcs"], x["lb"]) for x in a], [(3, 5881), (1, 1960)])
        self.assertIn("- 1 x 1/4 in A572 GR 50, 96 x 288 in, 1,960 lb at $0.66/lb", j["plan"]["releases"][0]["message"].replace("×", "x"))
        self.assertEqual(post("/plan/release/step", id=j["plan"]["releases"][0]["id"], to="undo")[1], 400)
        j = post("/cover", on=False)[2]
        self.assertEqual((len(j["state"]["buy"]["lines"]), j["plan"]["releases"]), (5, []))
        post("/cover", on=True)
        post("/plan/release/step", id=get("/state")[2]["plan"]["releases"][0]["id"], to="sent")
        self.assertEqual(post("/cover", on=False)[1], 400)

    def test_only_what_isnt_covered_goes_out_for_quotes(self):
        post("/plan/steel", rows=[{"name": "1/4 in A36", "stock": 5000, "lead": 4, "booked": {}, "used": {}}])
        s = post("/load", job={"no": "J1", "need": (dt.date.today() + dt.timedelta(30)).isoformat()}, steel="1/4 in A36, 48 x 96, 2\n1/2 in A36, 48 x 96, 1")[2]["state"]
        self.assertEqual(len(s["can_cover"]), 1)
        s = post("/cover", on=True)[2]["state"]
        self.assertEqual([x["gauge"] for x in s["buy"]["lines"]], ["1/2 in A36"])
        self.assertNotIn("1/4 in", s["ask"])

    def test_sample_and_real_never_mix(self):
        post("/plan/sample")
        s = post("/load", job={"no": "J1", "need": "2027-02-20"}, steel="1/4 in A572 GR 50, 48 x 96, 2")[2]["state"]
        self.assertEqual(s["can_cover"], {})
        self.assertEqual(post("/cover", on=True)[1], 400)
        post("/plan/clear")
        post("/plan/steel", rows=[{"name": "Mine", "stock": 5}])
        self.assertEqual(post("/plan/sample")[1], 400)
        post("/load", sample=True)
        self.assertEqual([x["name"] for x in get("/state")[2]["plan"]["steel"]], ["Mine"])            # loading the sample job leaves a real plan alone

    def test_typed_numbers_are_checked(self):
        q = [t["q"] for t in sp.periods(sp.empty())]
        self.assertEqual(post("/plan/steel", rows=[{"name": "A", "stock": "1,200", "lead": 6, "booked": {q[0]: "300"}, "used": {sp.past(sp.empty())[0]: ""}}])[1], 200)
        x = get("/state")[2]["plan"]["steel"][0]
        self.assertEqual((x["stock"], x["booked"][q[0]], x["used"]), (1200, 300, {}))
        for bad in ([{"name": "A", "stock": -1}], [{"name": "A", "stock": "lots"}], [{"name": "A"}, {"name": "a "}], [{"name": "A", "lead": 99}], [{"name": "A", "lead": "nan"}], [{"name": "A", "stock": "nan"}]):
            self.assertEqual(post("/plan/steel", rows=bad)[1], 400, bad)
        good = {"supplier": "S", "kind": "index", "take": False, "start": "2027-01-01", "end": "2027-06-30", "lines": [{"steel": x["id"], "lb": 100, "used": 10, "price": "0.7"}]}
        self.assertEqual(post("/plan/deal", deal=good)[1], 200)
        ln = good["lines"][0]
        for bad in ({"kind": ""}, {"take": "yes"}, {"end": "2026-01-01"}, {"supplier": " "}, {"lines": []}, {"lines": [{**ln, "used": 101}]}, {"lines": [{**ln, "price": "66"}]}, {"lines": [ln, ln]}, {"lines": "x"}):
            self.assertEqual(post("/plan/deal", deal={**good, **bad})[1], 400, bad)
        self.assertEqual(post("/plan/steel", rows=[{"name": "B"}])[1], 400)                                  # A is on an agreement
        self.assertEqual(post("/plan/steel", rows=[{"name": "ITAR controlled"}])[1], 400)
        self.assertEqual(post("/plan/nope")[1], 400)

    def test_plan_outlives_the_job_and_chat_reads_it(self):
        self.assertIn("No steel plan", b.run("steel_plan", {}))
        post("/load", sample=True)
        post("/clear")
        self.assertTrue(get("/state")[2]["plan"]["steel"])
        self.assertIn("Bluestem", b.run("steel_plan", {}))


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
