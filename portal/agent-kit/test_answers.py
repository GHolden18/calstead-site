"""Tests for answering the drawing reader's questions. Made-up parts, no model calls.  Run: python3 test_answers.py"""
import json
import os
import sys
import tempfile
import unittest

os.environ["AGENT_DATA_DIR"] = tempfile.mkdtemp()
os.environ.pop("PORTAL_AGENT_KEY", None)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import drawing_reader as d  # noqa: E402

ME = {"e": "estimator@example.com"}


def fld(key, value="", status="ok"):
    return {"key": key, "value": value, "source": "Note 1" if value else "", "status": status, "box": [], "label": dict(d.FIELDS)[key], "edited": False}


def ask(key, title, detail="", suggested=""):
    return {"key": key, "title": title, "detail": detail, "suggested": suggested, "answer": ""}


def part(no, desc, sheet=0, source="make", route="laser > deburr > brake", **kw):
    return {"part_no": no, "description": desc, "qty": "1", "material": "CRS", "thickness": ".075", "source": source, "sheet": sheet, "route": route, **kw}


def read(fields, questions=(), parts=None, bom=(), feats=None, route=("Laser cut", "Deburr", "Form"), shop_check=()):
    centers = {"Laser cut": "Fiber laser", "Deburr": "Deburr", "Form": "Press brake", "Powder coat": "Outside vendor"}
    res = {"fields": fields, "questions": list(questions), "route": [{"operation": o, "work_center": centers.get(o, "")} for o in route],
           "shop_check": list(shop_check), "unreadable": [], "bom_check": list(bom)}
    if parts is not None:
        res["parts"] = parts
    rid = os.urandom(6).hex()
    rec = {"id": rid, "at": "2026-12-25T10:00:00", "name": "x.pdf", "status": "done", "profile": "", "result": res}
    if feats:
        d.apply_checks(res, feats)
        rec["measured"] = {"std": 0.06, "feats": feats}
    os.makedirs(d._path("reads", rid), exist_ok=True)
    d._put(rec)
    return rid


def get(rid):
    return d.handle("GET", f"/reads/{rid}", {}, ME)[2]["read"]["result"]


def q_of(res, start):
    return next(q for q in res["questions"] if q["title"].startswith(start))


def answer(rid, start, ans="", **kw):
    kind, code, obj = d.handle("POST", f"/reads/{rid}/answer", {"id": q_of(get(rid), start)["id"], "answer": ans, **kw}, ME)
    assert code == 200, obj
    return obj["read"]["result"]


def val(res, key):
    return next((f["value"] for f in res["fields"] if f["key"] == key), None)


def ops(res):
    return [r["operation"] for r in res["route"]]


FEAT = {"units": "inch", "material_family": "aluminum", "thickness_in": .09, "bend_radius_in": -1, "items": [
    {"kind": "hole", "label": "Ø.250 hole", "text": "", "flag": False, "nums": [.25, .15, 1]}]}


class Answers(unittest.TestCase):
    def test_whole_loop_to_final_and_back(self):
        rid = read([fld("part_no", "MB-1"), fld("material", "", "missing"), fld("thickness", "0.090 in"), fld("finish", "TBD", "ask"),
                    fld("quantity", "250 per release", "ask"), fld("annual_qty", "", "missing")],
                   [ask("quantity", "About how many per year, and how many per release?"), ask("material", "What material?"), ask("finish", "What finish?")])
        self.assertEqual((get(rid)["open"], get(rid)["final"]), (3, False))
        r = answer(rid, "About how many", values={"annual": "5,000", "release": "250"})
        self.assertEqual((val(r, "annual_qty"), val(r, "release_qty"), val(r, "quantity")), ("5,000", "250", "250 per release"))
        r = answer(rid, "What material", "AL 5052-H32")
        self.assertEqual(r["shop_check"][0]["status"], "ok")
        self.assertEqual(r["open"], 1)
        r = answer(rid, "What finish", "Powder coat, RAL 7035")
        self.assertEqual(ops(r), ["Laser cut", "Deburr", "Form", "Powder coat"])
        self.assertTrue(r["final"])
        self.assertTrue(all(f["status"] == "ok" for f in r["fields"]))
        r = answer(rid, "What finish", "None")          # changed: the added step goes away again
        self.assertEqual(ops(r), ["Laser cut", "Deburr", "Form"])
        self.assertEqual(r["shop_check"][1:], [])
        r = answer(rid, "What finish", "")              # taken back
        self.assertEqual((val(r, "finish"), r["open"], r["final"]), ("TBD", 1, False))

    def test_ask_customer_is_not_answered(self):
        rid = read([fld("finish", "TBD", "ask")], [ask("finish", "What finish?")])
        r = answer(rid, "What finish", d.WAIT)
        self.assertEqual((r["open"], r["waiting"], r["final"], val(r, "finish")), (0, 1, False, "TBD"))

    def test_an_answer_never_wipes_what_the_drawing_said(self):
        m = d._merge
        self.assertEqual(m("8x .250 thru, 4x .191", "10-32 tap", "holes"), "8x .250 thru, 4x .191; 10-32 tap")
        self.assertEqual(m("5052 aluminum", "AL 5052-H32", "material"), "AL 5052-H32")
        self.assertEqual(m("5052 aluminum", "H32", "material"), "5052 aluminum; H32")
        self.assertEqual(m("Powder coat, color TBD", "RAL 7035", "finish"), "Powder coat, RAL 7035")
        self.assertEqual(m("0.090 in", "±.005", "thickness"), "0.090 in; ±.005")
        self.assertEqual(m("0.090 in", "Yes", "thickness"), "0.090 in")
        self.assertEqual(m("", "Yes", "welds"), "")
        self.assertEqual(m("per supplier standard", "0.06 in", "bend_radius"), "0.06 in")
        self.assertEqual(m(".075 / .060 / .105 in", ".081", "thickness", "bracket", ".105"), ".075 / .060 / .081 in")
        self.assertEqual(m("Pan .075, cover not specified", "0.06 in", "bend_radius", "cover"), "Pan .075, cover: 0.06 in")
        self.assertEqual(m("2 places, AWS D1.3", "Rivet it, no weld", "welds"), "Rivet it, no weld")
        self.assertEqual(m("2X .1050 in", "3", "holes", "", ".105"), "2X .1050 in; 3")

    def test_radius_answer_reruns_the_math(self):
        rid = read([fld("thickness", "0.090 in"), fld("bend_radius", "per supplier standard", "ask")],
                   [ask("bend_radius", "What inside bend radius?", "", "0.03 in")], feats=[[1, FEAT]])
        self.assertEqual(get(rid)["open"], 2)           # .15 from the bend is under 2T + .06
        r = answer(rid, "What inside", "0.03 in", assumed=True)
        # 2T + .03 = .21 still warns, and .03 is under 1T for aluminum: a new question, honestly raised
        self.assertIn("Can the inside bend radius open up?", [q["title"] for q in r["questions"]])
        r = answer(rid, "Can the inside bend radius", "0.09 in")
        self.assertEqual(val(r, "bend_radius"), "0.09 in")
        self.assertFalse([c for c in r["checks"] if c["check"] == "Bend radius" and c["status"] == "warn"])
        self.assertEqual(q_of(r, "Can the inside")["answer"], "0.09 in")
        r = answer(rid, "Can Ø.250 hole move", "Pierce it after forming")
        self.assertEqual(ops(r), ["Laser cut", "Deburr", "Form", "Pierce Ø.250 hole after forming"])
        self.assertEqual([c["status"] for c in r["checks"] if c["check"] == "Hole to bend"], ["settled"])
        self.assertTrue(r["final"])

    def test_package_mismatches_can_be_answered(self):
        bom = ["NC-15 Gusset is on the parts list (sheet 1) but has no detail sheet in this package."]
        bom = [bom[0].replace("NC-15", "NC-4415"), "NC-4411 Base pan: parts list says rev B, sheet 2 is rev C"]
        rid = read([fld("part_no", "NC-4410"), fld("revision", "B")],
                   [ask("revision", "Is NC-4411 rev B or rev C?", "The parts list calls NC-4411 rev B, but its sheet is rev C.")],
                   [part("NC-4411", "Base pan", 2), part("NC-4415", "Gusset")], bom)
        self.assertEqual(get(rid)["open"], 2)
        r = answer(rid, "Is NC-4411", "Rev C")
        self.assertEqual((r["parts"][0]["rev"], val(r, "revision"), len(r["bom_check"])), ("C", "B", 1))
        r = answer(rid, "NC-4415", "Customer supplies it")
        self.assertEqual((r["parts"][1]["source"], r["bom_check"], r["final"]), ("customer", [], True))
        r = answer(rid, "NC-4415", "Leave it out of the quote")
        self.assertEqual([p["part_no"] for p in r["parts"]], ["NC-4411"])
        r = answer(rid, "Is NC-4411", "")               # other answers still land on the right part
        self.assertEqual((r["parts"][0].get("rev"), len(r["parts"])), (None, 1))

    def test_question_about_one_part_by_name(self):
        rid = read([fld("part_no", "NC-4410"), fld("thickness", ".075 / .105 in", "ask")], [ask("thickness", "Is the bracket .105 or .081 thick?")],
                   [part("NC-4411", "Base pan", 2), part("NC-4413", "DIN rail bracket", 3, material="AL 5052-H32", thickness="12 ga (.105)")])
        self.assertEqual(q_of(get(rid), "Is the bracket")["form"]["choices"], [".105", ".081"])
        r = answer(rid, "Is the bracket", ".081")
        self.assertEqual((r["parts"][1]["thickness"], r["parts"][0]["thickness"], val(r, "thickness")), (".081", ".075", ".075 / .081 in"))
        self.assertEqual(r["shop_check"][-1]["status"], "ok")

    def test_blank_lines_corrections_and_route(self):
        rid = read([fld("part_no", "A-100"), fld("hardware", "", "missing")])
        self.assertEqual(q_of(get(rid), "Not on the drawing: hardware")["form"]["choices"], [d.SKIP])
        code, o = d.handle("POST", f"/reads/{rid}/field", {"key": "hardware", "value": "4x PEM S-832"}, ME)[1:]
        self.assertTrue(o["read"]["result"]["final"])
        r = answer(rid, "Not on the drawing: hardware", "")
        self.assertEqual((r["open"], val(r, "hardware")), (1, ""))
        r = answer(rid, "Not on the drawing: hardware", "4x PEM S-832")
        self.assertEqual(r["route"][-1]["work_center"], "PEM insertion press")
        d.handle("POST", f"/reads/{rid}/route", {"route": [{"operation": "Laser cut", "work_center": "Laser 2"}, {"operation": ""}]}, ME)
        self.assertEqual(get(rid)["route"], [{"operation": "Laser cut", "work_center": "Laser 2"}])

    def test_no_weld_takes_the_weld_step_away(self):
        rid = read([fld("welds", "Corners", "ask")], [ask("welds", "Are the corners welded?")], route=("Laser cut", "Form", "Weld corners"))
        self.assertEqual(ops(answer(rid, "Are the corners", "No welds, leave them open")), ["Laser cut", "Form"])

    def test_older_reads_and_older_pages(self):
        old = ask("finish", "What finish?")
        old["answer"] = "Zinc plate"
        rid = read([{**fld("finish", "Zinc plate"), "edited": True}, fld("material", "CRS", "ask")], [old, ask("material", "What grade?")])
        self.assertEqual((get(rid)["open"], val(get(rid), "finish")), (1, "Zinc plate"))
        code, o = d.handle("POST", f"/reads/{rid}/answer", {"index": 1, "answer": "CRS A1008"}, ME)[1:]
        self.assertTrue(o["read"]["result"]["final"])

    def test_refusals(self):
        rid = read([fld("finish", "", "missing")], [ask("quantity", "About how many per year, and how many per release?")])
        i = get(rid)["questions"][0]["id"]
        post = lambda what, body: d.handle("POST", f"/reads/{rid}/{what}", body, ME)[1]
        self.assertEqual(post("answer", {"id": i, "values": {"release": "5"}}), 400)
        self.assertEqual(post("answer", {"id": i, "answer": "ITAR part"}), 400)
        self.assertEqual(post("answer", {"id": "nope", "answer": "x"}), 404)
        self.assertEqual(post("answer", {"id": i, "answer": ["x"], "values": "y"}), 200)
        self.assertNotIn("base", d.handle("GET", f"/reads/{rid}", {}, ME)[2]["read"])

    def test_exports_say_draft_or_final(self):
        from openpyxl import load_workbook
        rid = read([fld("part_no", "A-1"), fld("finish", "TBD", "ask")], [ask("finish", "What finish?")], [part("A-2", "Lid", 1)])
        top = lambda: load_workbook(d.handle("GET", f"/reads/{rid}/xlsx", {}, ME)[1])["Quote sheet"]["A2"].value
        self.assertTrue(top().startswith("DRAFT, 1 question still open"))
        answer(rid, "What finish", "Zinc plate")
        self.assertTrue(top().startswith("FINAL"))
        with open(d.handle("GET", f"/reads/{rid}/csv", {}, ME)[1], encoding="utf-8") as f:
            self.assertIn("Zinc plate", f.read())


if __name__ == "__main__":
    unittest.main()
