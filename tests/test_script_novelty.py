import json
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import script_novelty as novelty


def script(app, hook, meaning, action, idea):
    return {"appKey":app, "hook":hook, "hookMeaning":meaning, "openingAction":action,
            "creativePremise":idea, "cta":"Call and meet a friend.",
            "scenes":[{"spoken":hook+" I spoke to someone. Call and meet a friend.", "visual":action}]}


PARCEL = script("hima","Who calls me most?","Who is her most frequent caller?",
                "An unmarked parcel lands in her palms.","Only the delivery rider rings until she makes a friend.")
CUE = script("yappr","Who clapped for my rehearsal?","A stranger applauds her rehearsal.",
             "An actor catches a falling cue card.","An actor forgets her monologue and her listener feeds her the line.")


class OriginalityTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("CREATE TABLE scripts(id TEXT PRIMARY KEY, body TEXT);"
                              "CREATE TABLE review_script_catalog(id TEXT PRIMARY KEY, body TEXT);")
        fixture = {
            "app": "hima",
            "sha256": "a" * 64,
            "visual": "Paper cranes on a windowsill.",
            "beatMap": {
                "viewerTakeaway": "A friend calls during a rain shower.",
                "spokenBeats": [{"role": "hook", "source": "The rain finally stopped!"}],
            },
        }
        self.enterContext(patch("film_writer.read_library", return_value=([fixture], "test-library")))

    def test_cross_language_cross_app_and_legacy(self):
        self.db.execute("INSERT INTO scripts VALUES(?,?)",("old",json.dumps({
            "appKey":"hima","hook":"எனக்கு யார் போன் பண்றது?",
            "scenes":[{"spoken":"எனக்கு யார் போன் பண்றது? பார்சல் அண்ணா.","visual":"A parcel lands in her hands."}]})))
        archive = novelty.history(self.db)
        self.assertIn("பார்சல்",archive[0]["story"])
        def translated(payload):
            self.assertEqual(payload["priorScripts"][0]["id"],"old")
            return {"matches":[{"candidate":1,"prior":"old","reason":"Same frequently calling delivery rider."}]}
        with self.assertRaisesRegex(novelty.DuplicateConcept,"delivery rider"):
            novelty.semantic_review([{**PARCEL,"appKey":"yappr"}],archive,translated)

    def test_peer_duplicate_and_allowed_shared_cta(self):
        row = novelty.card("stored",PARCEL)
        novelty.check_batch([CUE],[row])
        changed = {**CUE,"hook":"सुनो!","hookMeaning":PARCEL["hookMeaning"]}
        with self.assertRaisesRegex(novelty.DuplicateConcept,"meaning"):
            novelty.check_batch([changed],[row])
        with self.assertRaisesRegex(novelty.DuplicateConcept,"draft-1"):
            novelty.check_batch([PARCEL,PARCEL],[])
        changed = {**CUE,"hook":"WHO CALLS ME MOST!"}
        with self.assertRaisesRegex(novelty.DuplicateConcept,"hook"):
            novelty.check_batch([changed],[row])

    def test_review_copy_is_part_of_global_archive(self):
        self.db.execute("INSERT INTO review_script_catalog VALUES(?,?)",("review:4:1",json.dumps(PARCEL)))
        with self.assertRaisesRegex(novelty.DuplicateConcept,"review:4:1"):
            novelty.check_batch([PARCEL],novelty.history(self.db))

    def test_original_source_hook_is_reserved(self):
        source = next(row for row in novelty.history(self.db) if row["id"].startswith("film:"))
        with self.assertRaisesRegex(novelty.DuplicateConcept,"film:"):
            novelty.check_batch([{**CUE,"hook":source["hook"]}],[source])

    def test_competing_commit_reviewed_before_reservation(self):
        self.db.execute("INSERT INTO scripts VALUES(?,?)",("old",json.dumps(PARCEL)))
        self.db.commit()
        calls = []
        def judge(packet):
            calls.append(packet)
            if len(calls) == 1:
                # Simulate a different writer committing while the model compares the first snapshot.
                self.db.execute("INSERT INTO scripts VALUES(?,?)",("racing-writer",json.dumps(CUE)))
                self.db.commit()
            return {"matches":[]}
        with self.assertRaisesRegex(novelty.DuplicateConcept,"racing-writer"):
            with novelty.reviewed_transaction(self.db,[CUE],novelty.history(self.db),judge):
                self.fail("A duplicate reached the writer transaction.")
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.execute("SELECT count(*) FROM scripts").fetchone()[0],2)

    def test_digest_is_bound_to_video_and_material(self):
        draft = {**CUE}
        novelty.mark_reviewed(draft,"video-01")
        self.assertTrue(novelty.is_reviewed(draft,"video-01"))
        self.assertFalse(novelty.is_reviewed(draft,"video-02"))
        draft["openingAction"] = "Another action."
        self.assertFalse(novelty.is_reviewed(draft,"video-01"))


if __name__ == "__main__":
    unittest.main()
