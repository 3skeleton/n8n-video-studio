"""Persistent script reservations for the one-per-app test and 100-video production."""
from collections import Counter
import json
import re
import time


APP_KEYS = {"hima", "yappr", "blr_connect", "mixmatch", "chat_street", "himitra"}
RETIRED_APP_KEYS = {"jyotara"}
FORMATS = {"9x16": "9:16", "1x1": "1:1", "16x9": "16:9"}
CASTING_REVIEW_QUOTA = ("Casting review is paused because both review providers reached their quota. "
                        "Run the same test after capacity returns to review the saved image.")
TEST = "one-per-app-test"
FULL = "full-100"
SLOTS_TABLE = """CREATE TABLE IF NOT EXISTS manual_test_scripts(
    sid TEXT PRIMARY KEY, day TEXT NOT NULL, slot INTEGER NOT NULL, app TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'Hindi', UNIQUE(day,slot))"""


def init(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS manual_test_runs(
            day TEXT PRIMARY KEY, completed INTEGER NOT NULL DEFAULT 0, mode TEXT NOT NULL DEFAULT 'one-per-app-test')""")
        if "mode" not in {r[1] for r in db.execute("PRAGMA table_info(manual_test_runs)")}:
            db.execute("ALTER TABLE manual_test_runs ADD COLUMN mode TEXT NOT NULL DEFAULT 'one-per-app-test'")
        db.execute("DROP INDEX IF EXISTS manual_test_open")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS manual_run_open_mode ON manual_test_runs(mode) WHERE completed=0")
        db.execute("""CREATE TABLE IF NOT EXISTS manual_test_executions(
            execution_id TEXT PRIMARY KEY, day TEXT NOT NULL)""")
        db.execute(SLOTS_TABLE)
        if "language" not in {r[1] for r in db.execute("PRAGMA table_info(manual_test_scripts)")}:
            # The original seven-app schema had UNIQUE(day,app). Move its Hindi reservations atomically.
            db.execute("ALTER TABLE manual_test_scripts RENAME TO manual_test_scripts_v1")
            db.execute(SLOTS_TABLE)
            db.execute("""INSERT INTO manual_test_scripts(sid,day,slot,app)
                         SELECT sid,day,slot,app FROM manual_test_scripts_v1""")
            db.execute("DROP TABLE manual_test_scripts_v1")


def is_scoped(cfg):
    return cfg.get("manualRunMode") in (TEST, FULL) or cfg.get("onePerAppTest") is True


def require_active_apps(keys):
    if RETIRED_APP_KEYS.intersection(keys):
        raise ValueError("This batch includes a retired app. Use the current Studio portfolio for new work.")


def reserve_range(db, date, count):
    # The normal schedule uses 001..100. Older review batches also reserve ranges before writing.
    reserved = {int(sid[-3:]) for sid, in db.execute(
        "SELECT id FROM scripts WHERE id GLOB ?", (date + "-[0-9][0-9][0-9]",))}
    for (brief,) in db.execute("SELECT brief FROM days WHERE substr(day,1,10)=?", (date,)):
        old = json.loads(brief)
        offset = old.get("reviewIdOffset")
        if type(offset) is int:
            reserved.update(range(offset + 1, offset + old["scriptsPerDay"] + 1))
    for first in range(101, 1001 - count):
        if reserved.isdisjoint(range(first, first + count)):
            return first - 1
    raise ValueError("All available video IDs for this date have been reserved.")


def resume_casting_reviews(db, day):
    """Reopen only known quota holds with a saved image job and no video submission."""
    rows = db.execute("""SELECT s.id,c.id FROM scripts s JOIN clips c ON c.script=s.id
        JOIN character_sheets h ON h.script=s.id
        WHERE s.day=? AND s.state='needs_review' AND c.state='quoting' AND c.job IS NULL
        AND c.note=? AND h.note=? AND h.phase='poll' AND h.job IS NOT NULL AND h.media_id IS NULL""",
        (day,CASTING_REVIEW_QUOTA,CASTING_REVIEW_QUOTA)).fetchall()
    for sid,clip in rows:
        db.execute("UPDATE character_sheets SET owner_clip=NULL,lease=NULL,note=NULL WHERE script=?",(sid,))
        db.execute("UPDATE clips SET next_check=0,note=NULL WHERE id=?",(clip,))
        db.execute("UPDATE scripts SET state='queued' WHERE id=?",(sid,))


def start(db, brief_path, date, data, *, mode=TEST, languages_for=None, language_options=None):
    if mode not in (TEST, FULL):
        raise ValueError("Unknown manual production mode.")
    execution = str(data.get("executionId") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", execution):
        raise ValueError("Start the manual run with its n8n execution ID.")
    with db:
        db.execute("BEGIN IMMEDIATE")
        run = db.execute("""SELECT r.day,r.mode FROM manual_test_executions e
                            JOIN manual_test_runs r ON e.day=r.day WHERE e.execution_id=?""",(execution,)).fetchone()
        new_execution = run is None
        if run and run["mode"] != mode:
            raise ValueError("This n8n execution already belongs to another manual run mode.")
        if not run:
            run = db.execute("SELECT day FROM manual_test_runs WHERE mode=? AND completed=0",(mode,)).fetchone()
        if not run and mode == FULL:
            run = db.execute("SELECT day FROM manual_test_runs WHERE mode=? AND substr(day,1,10)=?",(mode,date)).fetchone()
        if run:
            day = run[0]
        else:
            cfg = json.loads(brief_path.read_text("utf-8-sig"))
            keys = [app["key"] for app in cfg["apps"]]
            if len(keys) != len(APP_KEYS) or set(keys) != APP_KEYS:
                raise ValueError("Manual production requires the current Studio app roster.")
            count = len(keys) if mode == TEST else 100
            if mode == FULL and (cfg["scriptsPerDay"] != count or
                    any(type(a["videos"]) is not int or a["videos"] < 1 for a in cfg["apps"]) or
                    sum(a["videos"] for a in cfg["apps"]) != count):
                raise ValueError("The app quotas must total exactly 100 videos for full production.")
            languages = ["Hindi"]
            if mode == FULL:
                languages = language_options(cfg,{"key":"portfolio","creativeLanguages":cfg.get("creativeLanguages")})
                for app in cfg["apps"]:
                    override = app.get("creativeLanguages") or ([app["language"]] if app.get("language") else None)
                    if override and language_options(cfg,{"key":app["key"],"creativeLanguages":override}) != languages:
                        raise ValueError(f"{app['key']}: full production uses the ordered portfolio creativeLanguages. "
                                         "Remove the app language override or match the portfolio list.")
            offset = reserve_range(db,date,count)
            prefix = "app-test" if mode == TEST else "full"
            day = f"{date}-{prefix}-{offset + 1:03d}"
            cfg.update(manualRunMode=mode, onePerAppTest=(mode==TEST), reviewIdOffset=offset,
                       scriptsPerDay=count, videosPerDay=0, allowReviewWriterFallback=True, reviewDraftEdits=True,
                       scenesPerVideo=1, secondsPerScene=15, aspectRatio="9:16",
                       creativeLanguages=languages)
            if mode == TEST:
                cfg["language"] = "Hindi"
            reservations = []
            for app in cfg["apps"]:
                app["creativeLanguages"] = cfg["creativeLanguages"]
                if mode == TEST:
                    app.update(videos=1, language="Hindi")
                first = len(reservations)+1
                langs = ["Hindi"] if mode==TEST else languages_for(cfg,app,day,first,app["videos"])
                reservations.extend((f"{date}-{offset+slot:03d}",day,slot,app["key"],lang)
                                    for slot,lang in enumerate(langs,first))
            allocation = Counter(r[-1] for r in reservations)
            if mode == FULL and (set(allocation)!=set(languages) or max(allocation.values())-min(allocation.values())>1):
                raise ValueError("Full production must balance its 100 slots across the selected portfolio languages.")
            db.execute("INSERT INTO days(day,brief) VALUES(?,?)", (day,json.dumps(cfg, ensure_ascii=False)))
            db.execute("INSERT INTO manual_test_runs(day,mode) VALUES(?,?)", (day,mode))
            db.executemany("INSERT INTO manual_test_scripts(sid,day,slot,app,language) VALUES(?,?,?,?,?)",reservations)
        if new_execution:
            resume_casting_reviews(db,day)
        db.execute("INSERT OR IGNORE INTO manual_test_executions VALUES(?,?)", (execution,day))
    slots = scope(db,day,mode)
    keys = list(dict.fromkeys(row["app"] for row in slots))
    require_active_apps(keys)
    return {"day":day,"appKeys":keys,"language":"Hindi" if mode==TEST else "Portfolio","mode":mode,
            "scriptCount":len(slots),"target":len(slots),"scriptsByLanguage":dict(Counter(r["language"] for r in slots))}


def scope(db, day, mode=None):
    run=db.execute("""SELECT r.mode,d.brief FROM manual_test_runs r JOIN days d ON d.day=r.day
                      WHERE r.day=?""",(day,)).fetchone()
    if not run or run[0] not in (TEST,FULL) or (mode is not None and run[0]!=mode):
        raise ValueError("Choose a reserved run for this manual production option.")
    rows = db.execute("SELECT sid,slot,app,language FROM manual_test_scripts WHERE day=? ORDER BY slot", (day,)).fetchall()
    keys={app["key"] for app in json.loads(run[1])["apps"]}
    target=len(keys) if run[0]==TEST else 100
    if [r["slot"] for r in rows] != list(range(1,target+1)) or {r["app"] for r in rows} != keys:
        raise ValueError("The reserved script slots do not match this run.")
    return rows


def release(db, day):
    # Caller verifies every actual Sheets row and records its receipt in this transaction.
    entries=scope(db,day)
    require_active_apps(r["app"] for r in entries)
    for spec in entries:
        sid = spec["sid"]
        row = db.execute("SELECT body,state FROM scripts WHERE id=? AND day=? AND slot=?",
                         (sid, day, spec["slot"])).fetchone()
        if not row:
            raise ValueError("A reserved test script is missing.")
        body = json.loads(row["body"])
        if (body.get("appKey") != spec["app"] or body.get("language") != spec["language"] or
                body.get("editProfile") != "performance-v2" or len(body.get("scenes", [])) != 1):
            raise ValueError(f"The reserved test script {sid} does not match its app, language or single master.")
        if row["state"] == "script_only":
            db.execute("INSERT INTO clips(id,script,pos,state) VALUES(?,?,0,'ready')", (sid+"-1",sid))
            db.execute("UPDATE scripts SET state='queued' WHERE id=?", (sid,))
        clips = db.execute("SELECT id,pos FROM clips WHERE script=?", (sid,)).fetchall()
        if len(clips) != 1 or tuple(clips[0]) != (sid+"-1",0):
            raise ValueError(f"The test requires exactly one generation clip for {sid}.")


def status(db, day, mode=None, *, detail=False):
    entries = scope(db, day,mode)
    videos, blocked, pending = [], [], []
    delivered = assets = posted = jobs = 0
    now = time.time()
    for spec in entries:
        sid = spec["sid"]
        row = db.execute("""SELECT s.state,c.state AS clip_state,c.note,c.next_check,c.job,
                cost.posted AS posted FROM scripts s LEFT JOIN clips c ON c.script=s.id AND c.pos=0
                LEFT JOIN cost_rows cost ON cost.sid=s.id WHERE s.id=? AND s.day=?""", (sid,day)).fetchone()
        links = {FORMATS[token.rsplit("~",1)[1]]: url for token,url in db.execute(
            "SELECT script,url FROM drive_deliveries WHERE script IN (?,?,?) AND file_id!='' AND checksum!='' AND url!=''",
            tuple(sid+"~"+fmt for fmt in FORMATS))}
        state = row["state"] if row else "writing"
        clip_state = row["clip_state"] if row else None
        done = state == "delivered" and len(links) == len(FORMATS)
        accounted = bool(row and row["posted"])
        videos.append({"app": spec["app"], "script": sid, "language":spec["language"], "state": state, "clipState": clip_state,
                       "formats": links, "costPosted": accounted})
        assets += len(links)
        posted += accounted
        delivered += done
        jobs += int(bool(row and row["job"]))
        if done and accounted:
            continue
        if state in ("needs_review","failed") or clip_state == "failed":
            blocked.append(f"{spec['app']} {sid}: {row['note'] or state}")
            if row["posted"] == 0:
                pending.append(spec["app"])
        elif clip_state == "submitting" and (row["next_check"] or 0) <= now:
            blocked.append(f"{spec['app']}: check the Higgsfield submission receipt before retrying")
        elif state == "delivered" and not done:
            blocked.append(f"{spec['app']}: Drive delivery receipts are incomplete")
        else:
            pending.append(spec["app"])
    progress = "waiting"
    reason = "Waiting for remaining studio work."
    if delivered == len(entries) and posted == len(entries):
        with db:
            db.execute("UPDATE manual_test_runs SET completed=1 WHERE day=?", (day,))
        progress, reason = "complete", f"{delivered} videos, {assets} Drive files and {posted} verified cost rows."
    elif blocked and not pending:
        progress, reason = "attention", " | ".join(blocked)
    return {"day": day, "progress": progress, "reason": reason, "issues": blocked, "retryAfterSeconds": 10,
            "target":len(entries),"deliveredCount":delivered,"assetCount":assets,"costRows":posted,"jobCount":jobs,
            "videos":videos if len(entries)<100 or detail or progress!="waiting" else []}
