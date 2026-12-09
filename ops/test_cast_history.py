"""Offline checks for the one-character-per-video production path."""
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import cast_history
import character_sheet
import casting_review


class CastingTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""CREATE TABLE scripts(id TEXT PRIMARY KEY,day TEXT,body TEXT,state TEXT);
            CREATE TABLE clips(id TEXT PRIMARY KEY,script TEXT,job TEXT,note TEXT,state TEXT,next_check REAL);""")
        character_sheet.init(self.db)
        for sid in ("one","two"):
            self.db.execute("INSERT INTO scripts VALUES(?,?,?,?)", (sid,"day",json.dumps({"scenes":[{}]}),"queued"))
            self.db.execute("INSERT INTO clips(id,script,state,next_check) VALUES(?,?,'quoting',100)",(sid,sid))
        self.design={"identity":"heart shaped jaw, high rounded cheeks, blunt cropped fringe",
                     "wardrobe":"pleated indigo linen dungarees, horn buttons and broad shoulder straps",
                     "setting":"backstage costume alcove, curved garment rail and a chipped red sewing table"}

    def test_retry_and_distinct_dimensions(self):
        with self.db:
            cast_history.reserve(self.db,"one","unchanged",self.design)
            cast_history.reserve(self.db,"one","unchanged",self.design)
        second={"identity":"long angular chin fine arched brows and two loose braids",
                "wardrobe":"embroidered crinkle cotton sari with crossbody tool bag",
                "setting":"tram ticket booth, fluted glass counter and brass change tray"}
        for key in self.design:
            with self.assertRaisesRegex(cast_history.Collision,key), self.db:
                cast_history.reserve(self.db,"two","other",{**second,key:self.design[key]})
        with self.db:
            cast_history.reserve(self.db,"two","other",second)
        with self.assertRaisesRegex(cast_history.Collision,"changed"):
            cast_history.assigned(self.db,"one","edited")

    def test_legacy_starter_cannot_be_rebound(self):
        for sid in ("one","two"):
            self.db.execute("""INSERT INTO character_sheets(script,body_sha,prompt,phase,job,media_id)
                VALUES(?,'d','existing','ready','historical-job','historical-portrait')""",(sid,))
        result=character_sheet.next_step(self.db,{"sid":"two"},{"clip":"two","lease":100},"d","new prompt")
        self.assertEqual(result["status"],"needs_review")
        self.assertIn("one",result["reason"])

    def test_identical_or_recompressed_portrait_held(self):
        with self.db:
            cast_history.remember(self.db,("one","original","ff"*32,"one/portrait.jpg"))
            cast_history.remember(self.db,("one","original","ff"*32,"one/portrait.jpg"))
        for sha,visual in (("original","00"*32),("recompressed","ff"*31+"fc")):
            with self.assertRaises(cast_history.Collision), self.db:
                cast_history.remember(self.db,("two",sha,visual,"two/portrait.jpg"))
        self.assertEqual(self.db.execute("SELECT count(*) FROM video_cast_approvals").fetchone()[0],1)

    def test_existing_historic_scripts_are_considered(self):
        self.db.execute("UPDATE scripts SET state='delivered', body=? WHERE id='one'",
                        (json.dumps({"castBrief":self.design["wardrobe"],"scenes":[{}]}),))
        self.assertTrue(cast_history.context(self.db,"two",{}))
        with self.assertRaisesRegex(cast_history.Collision,"wardrobe"), self.db:
            cast_history.reserve(self.db,"two","new",self.design)

    def test_all_archive_pages_are_reviewed_in_bounded_cached_groups(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            paths=[root/(str(i)+".jpg") for i in range(8)]
            for i,p in enumerate(paths):
                p.write_bytes(b"\xff\xd8\xffmock"+bytes([i]))
            calls=[]
            def fake_model(name,instruction,brief,**kwargs):
                calls.append(brief["occupiedPanelsPerArchivePage"])
                checks=dict.fromkeys(casting_review.CHECKS,True)
                if 5 in calls[-1]:
                    checks["originalCharacter"]=False
                return json.dumps({"checks":checks,"reason":"Compared all occupied panels."}),None
            pages=list(zip(paths[3:],(12,12,12,12,5)))
            for _ in range(2):
                verdict=casting_review.review_casting({"scenes":[{}]},"Tamil",paths[0],paths[1],{},
                            "day",1,fake_model,paths[2:3],pages)
                self.assertFalse(verdict["approved"])
            self.assertEqual(calls,[[12,12,12],[12,5]])


if __name__=="__main__":
    unittest.main()
