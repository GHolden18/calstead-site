"""Clearing real work must leave a copy in the trash; the sample must not. No model calls.  Run: python3 test_trash.py"""
import glob
import json
import os
import sys
import tempfile
import time
import unittest

os.environ["AGENT_DATA_DIR"] = tempfile.mkdtemp()
os.environ["CREW_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agent_store as store  # noqa: E402
import buyer as b  # noqa: E402
import chat_convos as chat  # noqa: E402
import planner as p  # noqa: E402

ME = {"e": "pat@shop.com"}


def kept(name):
    return glob.glob(os.path.join(store.DIR, "trash", "*", name))


class Trash(unittest.TestCase):
    def setUp(self):
        for box in glob.glob(os.path.join(store.DIR, "trash", "*")):
            p.shutil.rmtree(box)

    def post(self, mod, path, **data):
        kind, code, r = mod.handle("POST", path, data, ME)
        self.assertEqual(code, 200, r)
        return r

    def test_planner(self):
        self.post(p, "/load", sample=True)
        self.post(p, "/clear")
        self.assertFalse(kept("*"), "the sample isn't worth keeping")
        for how in ({"path": "/clear"}, {"path": "/load", "sample": True}):   # both used to erase a real plan
            p.save_plan({**p.empty_plan(), "builds": [{"id": "x"}]})
            os.makedirs(p._file("updates"), exist_ok=True)
            open(p._file("updates", "u.json"), "w").close()
            self.post(p, **how)
            with open(kept("plan.json")[0]) as f:
                self.assertEqual(json.load(f)["builds"], [{"id": "x"}])
            self.assertTrue(kept("updates/u.json"))
            self.setUp()
        self.assertTrue(p.load_plan()["sample"])

    def test_buyer(self):
        self.post(b, "/load", sample=True)
        self.post(b, "/clear")
        self.assertFalse(kept("*"))
        for how in ({"path": "/clear"}, {"path": "/load", "sample": True}):
            b.save({**b.sample_day("buy"), "sample": False, "bought": "keep me"})
            os.makedirs(b._file("mail"), exist_ok=True)
            open(b._file("mail", "m.json"), "w").close()
            self.post(b, **how)
            with open(kept("buyer/state.json")[0]) as f:
                self.assertEqual(json.load(f)["bought"], "keep me")
            self.assertTrue(kept("buyer/mail/m.json"))
            self.setUp()

    def test_steel_plan(self):
        plan = {**b.sp.sample(), "sample": False}
        b.save_plan(plan)
        b.change_plan(None, plan, "clear", {}, ME)
        self.assertTrue(kept("plan.json"))

    def test_chat(self):
        chat._mkdir(chat.CONVOS)
        chat._save_index([{"id": "a" * 12, "title": "t", "updated": 1}])
        chat._write_private(os.path.join(chat.CONVOS, "a" * 12 + ".jsonl"), "hello")
        chat.delete_convo("a" * 12)
        chat.delete_convo("b" * 12)                                       # never existed: no error
        self.assertEqual([c["id"] for c in chat.convos()], [])
        with open(kept("a" * 12 + ".jsonl")[0]) as f:
            self.assertEqual(f.read(), "hello")

    def test_thirty_days(self):
        root = os.path.join(store.DIR, "trash")
        for age in (29, 31):
            os.makedirs(os.path.join(root, f"{int(time.time()) - age * 86400}-{age}"))
        store.trash("/nothing/here")
        self.assertEqual([n[-2:] for n in os.listdir(root)], ["29"])


if __name__ == "__main__":
    unittest.main()
