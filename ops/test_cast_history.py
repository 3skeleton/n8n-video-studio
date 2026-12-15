"""Offline checks for the one-character-per-video production path."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import cast_history
import character_sheet
import casting_review
import manual_test
import prompt_engineer


class WardrobeTests(unittest.TestCase):
    def test_default_cast_and_six_distinct_styles(self):
        script={"scenes":[{"sceneHeading":"A kitchen","visual":"She lifts a kettle."}]}
        prompt=prompt_engineer.character_sheet_prompt(script,"Tamil")
        self.assertIn("adult Indian woman", prompt)
        self.assertIn("independently of the spoken language", prompt)
        self.assertIn("fine skin texture", prompt)
        self.assertIn("catchlights", prompt)
        self.assertEqual(character_sheet.image_args(prompt)["params"]["aspect_ratio"], "3:2")
        day="2026-12-10-hima"
        styles=[prompt_engineer.wardrobe_style(day,f"2026-12-10-{i:03d}") for i in range(101,107)]
        self.assertEqual(len(set(styles)),6)
        for garment in ("jeans","day dress","midi skirt","kurta"):
            self.assertTrue(any(garment in s for s in styles))
        self.assertEqual(styles[0],prompt_engineer.wardrobe_style(day,"2026-12-10-101"))

    def test_hima_portrait_and_no_caption_defaults(self):
        options = prompt_engineer.production_options({}, {"key":"hima"})
        self.assertEqual(options, {"creatorPortrait":True, "creatorFraming":"waist-up", "subtitles":False})
        script = {"appKey":"hima", "scenes":[{"visual":"She listens."}], **options}
        prompt = prompt_engineer.character_sheet_prompt(script, "Tamil")
        params = character_sheet.image_args(prompt)["params"]
        self.assertEqual((params["aspect_ratio"], params["resolution"], params["quality"]), ("9:16","4k","high"))
        self.assertIn("waist up", prompt)
        self.assertIn("relaxed eyelids", prompt)
        self.assertNotIn("three equal-width", prompt)
        self.assertNotIn("videoResolution", options)

    def test_explicit_brief_options_and_invalid_values(self):
        cfg={"videoResolution":"4k", "subtitles":False, "creatorFraming":"full-body"}
        other=prompt_engineer.production_options(cfg, {"key":"mixmatch","subtitles":True})
        self.assertEqual(other, {"creatorPortrait":False,"subtitles":True,"videoResolution":"4k"})
        for invalid in ({"creatorPortrait":"yes"}, {"subtitles":"false"}, {"creatorFraming":"close"}):
            with self.assertRaises(ValueError):
                prompt_engineer.production_options(invalid, {"key":"hima"})


class OpeningFrameTests(unittest.TestCase):
    def setUp(self):
        self.frame = ("The ceiling pendant is unlit. A switched-on torch held beside the table casts a visible pool "
                      "across the tabletop. A little dusk light from the doorway keeps her face readable.")
        self.script = {
            "castBrief": "An adult creator in a cotton T-shirt.",
            "openingAction": "The creator switches on a torch during a power cut.",
            "creativePremise": "When electricity returns, she switches off the torch.",
            "continuity": "At the end the ceiling fixture comes back on.",
            "scenes": [{"sceneHeading": "Dining nook at dusk", "visual":
                        "She turns on a torch. Later, the ceiling fixture comes back on."}],
        }

    def test_still_uses_only_opening_state(self):
        prompt = prompt_engineer.character_sheet_prompt(self.script, "Hindi", self.frame)
        self.assertEqual(prompt_engineer.image_prompt_first_frame(prompt), self.frame)
        self.assertNotIn("electricity returns", prompt)
        self.assertNotIn("comes back on", prompt)
        self.assertIn("exact same opening instant", prompt)
        self.assertIsNone(prompt_engineer.image_prompt_first_frame("Earlier approved casting prompt"))

    def test_full_body_keeps_action_and_rejects_a_distorted_face(self):
        script={**self.script,"appKey":"hima","creatorFraming":"full-body"}
        prompt=prompt_engineer.character_sheet_prompt(script,"Tamil",self.frame)
        self.assertIn("head-to-toe",prompt)
        self.assertIn("floor below both shoes",prompt)
        self.assertNotIn("mid-step",prompt)
        self.assertEqual(prompt_engineer.image_prompt_first_frame(prompt),self.frame)
        with tempfile.TemporaryDirectory() as folder:
            portrait=Path(folder)/"portrait.jpg"
            portrait.write_bytes(b"\xff\xd8\xffmock")
            def review(_model,instruction,brief,**_):
                self.assertIn("both shoes",instruction)
                self.assertIn("mismatched gaze",instruction)
                self.assertNotIn("middle reference",instruction)
                self.assertEqual(brief["approvedFirstFrame"],self.frame)
                checks=dict.fromkeys(casting_review.CHECKS,True)
                checks["photographicRealism"]=False
                return json.dumps({"checks":checks,"reason":"Distorted eyes."}),None
            verdict=casting_review.review_casting(script,"Tamil",portrait,portrait,{},"day",1,review,
                                                  wide_opening=True,opening_frame=self.frame)
            self.assertFalse(verdict["approved"])

    def test_portrait_stays_left_of_an_offset_divider(self):
        ffmpeg = character_sheet.binary("ffmpeg")
        with tempfile.TemporaryDirectory() as work:
            sheet = Path(work) / "uneven-panels.png"
            portrait = Path(work) / "opening.jpg"
            subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=red:s=1200x800",
                            "-vf", "drawbox=x=381:y=0:w=819:h=800:color=blue:t=fill",
                            "-frames:v", "1", "-threads", "1", str(sheet)], check=True, timeout=20)
            character_sheet.extract_portrait(sheet, portrait)
            edge = subprocess.check_output([ffmpeg, "-v", "error", "-i", str(portrait),
                "-vf", "format=rgb24,crop=1:1:iw-1:ih/2", "-frames:v", "1", "-threads", "1",
                "-f", "rawvideo", "pipe:1"], timeout=20)
            red, green, blue = edge
            self.assertGreater(red, 220)
            self.assertLess(max(green, blue), 35)

    def test_missing_light_still_holds_upload(self):
        with tempfile.TemporaryDirectory() as folder:
            sheet = Path(folder)/"sheet.jpg"
            portrait = Path(folder)/"start.jpg"
            for path in (sheet, portrait):
                path.write_bytes(b"\xff\xd8\xffmock")

            def review(_model, instruction, brief, **_):
                self.assertEqual(brief["approvedFirstFrame"], self.frame)
                self.assertNotIn("action", brief)
                self.assertNotIn("continuity", brief)
                self.assertIn("which practical source is on", instruction)
                checks = dict.fromkeys(casting_review.CHECKS, True)
                checks["portraitFraming"] = False
                return json.dumps({"checks": checks, "reason": "The ceiling pendant is still lit."}), None

            verdict=casting_review.review_casting(self.script,"Hindi",sheet,portrait,{},"day",1,review,
                                                   wide_opening=True,opening_frame=self.frame)
            self.assertFalse(verdict["approved"])
            self.assertTrue(verdict["checks"]["castAndWardrobe"])

    def test_quota_denial_releases_claim_but_ambiguous_failure_does_not(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            sheet=root/"sheet.jpg"
            portrait=root/"portrait.jpg"
            for path in (sheet,portrait):
                path.write_bytes(b"\xff\xd8\xffmock")

            def quota(*_, **__):
                raise ValueError("OpenAI returned 429 (credit_balance_exhausted).")

            def review():
                return casting_review.review_casting(self.script,"Hindi",sheet,portrait,{},"day",1,quota)

            with patch("casting_review.run_codex",side_effect=casting_review.CodexUsageLimit):
                with self.assertRaises(casting_review.ReviewQuotaUnavailable):
                    review()
            self.assertFalse(list(root.glob("*.pending")))
            with patch("casting_review.run_codex",side_effect=RuntimeError("Lost connection")):
                with self.assertRaisesRegex(RuntimeError,"Lost connection"):
                    review()
            self.assertEqual(len(list(root.glob("*.pending"))),1)
            with self.assertRaisesRegex(ValueError,"review for these images is pending"):
                review()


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

    def test_manual_retry_reuses_only_saved_quota_held_image(self):
        self.db.execute("UPDATE scripts SET state='needs_review'")
        for sid,note in (("one",manual_test.CASTING_REVIEW_QUOTA),("two","Lighting did not match.")):
            self.db.execute("UPDATE clips SET note=? WHERE script=?",(note,sid))
            self.db.execute("""INSERT INTO character_sheets(script,body_sha,prompt,phase,job,note)
                VALUES(?,'d','existing','poll',?,?)""",(sid,sid+"-image",note))
        manual_test.resume_casting_reviews(self.db,"day")
        rows=self.db.execute("""SELECT s.id,s.state,c.job,h.job,h.phase FROM scripts s
            JOIN character_sheets h ON h.script=s.id JOIN clips c ON c.script=s.id ORDER BY s.id""").fetchall()
        self.assertEqual(list(map(tuple,rows)),[
            ("one","queued",None,"one-image","poll"),
            ("two","needs_review",None,"two-image","poll"),
        ])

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
