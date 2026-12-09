"""Reserve each fictional lead, wardrobe and set for one Studio video."""
import hashlib
import json
import re
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile


VERSION = "one-character-per-video-v1"
FIELDS = ("identity", "wardrobe", "setting")
SCHEMA = {"type":"object", "additionalProperties":False, "required":list(FIELDS),
          "properties":{key:{"type":"string"} for key in FIELDS}}
STOP = set("a an the at in on of from by with and to her his their she he this that adult woman man indian creator wearing wears face face's hair room realistic natural fictional dark black brown eyes skin light background opening".split())


class Collision(ValueError):
    pass


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS video_cast_designs(
        script TEXT PRIMARY KEY, body_sha TEXT NOT NULL, design TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS video_cast_images(
        script TEXT PRIMARY KEY, image_sha TEXT NOT NULL, visual_hash TEXT NOT NULL, thumbnail TEXT NOT NULL)""")
    db.execute("CREATE TABLE IF NOT EXISTS video_cast_approvals(script TEXT PRIMARY KEY,image_sha TEXT NOT NULL)")
    db.execute("CREATE INDEX IF NOT EXISTS video_cast_image_hash ON video_cast_images(image_sha)")
    db.execute("CREATE INDEX IF NOT EXISTS studio_cast_media_id ON character_sheets(media_id)")
    db.execute("CREATE INDEX IF NOT EXISTS studio_cast_image_job ON character_sheets(job)")


def tokens(text):
    words = set(re.findall(r"[^\W\d_]+", text.casefold()))
    return {w.rstrip("s") for w in words if w not in STOP and len(w) > 2}


def similarity(a, b):
    return len(a & b) / max(1, len(a | b))


def history(db, sid):
    for row in db.execute("""SELECT s.id,CASE WHEN d.design IS NULL THEN s.body END AS body,d.design FROM scripts s
        LEFT JOIN video_cast_designs d ON d.script=s.id
        WHERE s.id<>? AND (d.script IS NOT NULL OR s.state IN ('delivered','rendered')
        OR EXISTS(SELECT 1 FROM character_sheets c WHERE c.script=s.id)
        OR EXISTS(SELECT 1 FROM clips c WHERE c.script=s.id AND c.job IS NOT NULL))
        ORDER BY s.rowid DESC""",(sid,)):
        if row["design"]:
            yield row["id"], json.loads(row["design"]), True
        else:
            script = json.loads(row["body"])
            cast = script.get("castBrief", "")
            opening = (script.get("scenes") or [{}])[0]
            yield row["id"], {"identity":cast, "wardrobe":cast,
                "setting":" ".join([script.get("continuity", ""),opening.get("sceneHeading", ""),opening.get("visual", "")])}, False


def assigned(db, sid, body_sha):
    row = db.execute("SELECT body_sha,design FROM video_cast_designs WHERE script=?", (sid,)).fetchone()
    if row and body_sha != row["body_sha"]:
        raise Collision("The approved script changed after its character design was assigned.")
    return json.loads(row["design"]) if row else None


def context(db, sid, script):
    # Mix recent and plot-adjacent designs; the actual reservation checks the entire archive.
    query = tokens(script.get("castBrief","") + " " + script.get("creativePremise",""))
    rows = list(history(db,sid))
    similar = sorted(rows,key=lambda r: similarity(query,tokens(" ".join(r[1].values()))),reverse=True)[:6]
    selected = dict((i,d) for i,d,_ in (similar+rows[:5]))
    return [{"identity":d["identity"][:270],"wardrobe":d["wardrobe"][:200],"setting":d["setting"][:270]}
            for d in selected.values()]


def validate_design(design):
    if not isinstance(design,dict) or set(design)!=set(FIELDS):
        raise Collision("Provide separate, concrete English descriptions for the face, wardrobe and physical setting.")
    for key in FIELDS:
        value = design[key]
        if (not isinstance(value,str) or not 8 <= len(value.strip()) <= 450 or len(tokens(value)) < 3
                or re.search(r"https?://|[<>\x00]|#[0-9a-fA-F]{3,8}\b", value)):
            raise Collision("Describe the " + key + " with several specific, camera-visible features.")


def reserve(db, sid, body_sha, design):
    # Take SQLite's writer lock before reading the reservation set, also across worker processes.
    db.execute("UPDATE video_cast_designs SET design=design WHERE script=?", (sid,))
    current = assigned(db,sid,body_sha)
    if current:
        if current != design:
            raise Collision("This video's existing casting design must be used verbatim.")
        return
    validate_design(design)
    for other, previous, structured in history(db,sid):
        for key in FIELDS:
            candidate, old = tokens(design[key]), tokens(previous[key])
            match = similarity(candidate,old)
            if match >= 0.58 or (len(candidate & old)>=3 and len(candidate & old)/len(candidate)>= (0.86 if structured else 0.91)):
                raise Collision(f"The {key} repeats the design for {other}. Create a visibly different {key}.")
    db.execute("INSERT INTO video_cast_designs VALUES(?,?,?)",(sid,body_sha,json.dumps(design,sort_keys=True)))


def resource_owner(db, sid, field, value):
    if field not in ("job","media_id") or not value:
        return None
    row = db.execute(f"SELECT script FROM character_sheets WHERE {field}=? AND script<>? LIMIT 1",
                     (value,sid)).fetchone()
    return row["script"] if row else None


def visual_sample(source, target, ffmpeg):
    # A tiny grayscale fingerprint finds similar images; visual QA judges the actual design.
    target.parent.mkdir(parents=True,exist_ok=True)
    args=[ffmpeg,"-hide_banner","-loglevel","error","-threads","1","-nostdin","-y"]
    seek=["-ss","0.75"] if source.suffix.lower()==".mp4" else []
    subprocess.run([*args,*seek,"-i",str(source),"-vf","scale=176:312:force_original_aspect_ratio=increase,crop=176:312",
                    "-frames:v","1","-threads","1","-q:v","3",str(target)],check=True,timeout=30,capture_output=True)
    gray=subprocess.check_output([*args,"-i",str(target),"-vf","scale=17:16,format=gray",
                                  "-frames:v","1","-threads","1","-f","rawvideo","-"],timeout=15)
    if len(gray)!=17*16:
        raise ValueError("The casting preview could not be sampled.")
    bits="".join("1" if gray[y*17+x+1]>gray[y*17+x] else "0" for y in range(16) for x in range(16))
    return format(int(bits,2),"064x")


def image_entry(source, target, ffmpeg):
    signature=visual_sample(source,target,ffmpeg)
    # Legacy videos have a sampled frame. New and existing portrait files use their original bytes.
    path=target if source.suffix.lower()==".mp4" else source
    return hashlib.sha256(path.read_bytes()).hexdigest(),signature


def legacy_images(db):
    return list(db.execute("""SELECT s.id,s.day FROM scripts s LEFT JOIN video_cast_images im ON im.script=s.id
        WHERE im.script IS NULL AND (s.state IN ('rendered','delivered')
        OR EXISTS(SELECT 1 FROM character_sheets c WHERE c.script=s.id AND c.phase='ready'))"""))


def legacy_previews(root, rows, ffmpeg):
    for row in rows:
        folder=root/row["day"]/row["id"]
        src=next((f for f in (folder/"character-start.jpg",folder/"scene-1.mp4") if f.is_file()),None)
        if src:
            target=root/".cast-history"/(hashlib.sha256(row["id"].encode()).hexdigest()+".jpg")
            image_sha, visual_hash=image_entry(src,target,ffmpeg)
            yield row["id"],image_sha,visual_hash,str(target.relative_to(root))


def comparison(db, root, sid, portrait, design, ffmpeg):
    target=portrait.parent/"cast-history-preview.jpg"
    image_sha,visual_hash=image_entry(portrait,target,ffmpeg)
    rows=list(db.execute("SELECT rowid,* FROM video_cast_images WHERE script<>? ORDER BY rowid", (sid,)))
    designs={i:d for i,d,_ in history(db,sid)}
    distances={}
    for row in rows:
        distance=(int(row["visual_hash"],16)^int(visual_hash,16)).bit_count()
        if row["image_sha"]==image_sha or distance<=3:
            raise Collision("The generated portrait duplicates the image from "+row["script"]+".")
        distances[row["script"]]=distance
    picks=[]
    if rows:
        picks.append(min(rows,key=lambda r:distances[r["script"]]))
        for key in FIELDS:
            picks.append(max(rows,key=lambda r:similarity(tokens(design[key]),tokens(designs.get(r["script"],{}).get(key,"")))))
    # Older Hima ads can share an identical asset; each unique preview is shown once.
    refs={r["image_sha"]:root/r["thumbnail"] for r in picks}
    archive={r["image_sha"]:root/r["thumbnail"] for r in rows}
    watermark=max((r["rowid"] for r in rows),default=0)
    return (sid,image_sha,visual_hash,str(target.relative_to(root))), list(refs.values()), archive, watermark


def contact_pages(root,archive,ffmpeg):
    """Every distinct earlier look appears in the review, even after a complete restyle."""
    result=[]
    portraits=list(archive.items())
    cache=root/".cast-history"/"contacts"
    cache.mkdir(parents=True,exist_ok=True)
    for start in range(0,len(portraits),12):
        group=portraits[start:start+12]
        key=hashlib.sha256(("4x3-v1:"+",".join(sha for sha,_ in group)).encode()).hexdigest()
        page=cache/(key+".jpg")
        if not page.is_file():
            source=b"".join(preview.read_bytes() for _,preview in group)
            with NamedTemporaryFile(dir=cache,suffix=".jpg",delete=False) as fresh:
                pending=Path(fresh.name)
            try:
                subprocess.run([ffmpeg,"-loglevel","error","-y","-threads","1","-f","image2pipe","-c:v","mjpeg",
                        "-i","pipe:0","-vf","tile=4x3:padding=4:margin=2:color=gray","-frames:v","1",
                        "-threads","1","-q:v","3",str(pending)],input=source,check=True,timeout=45,capture_output=True)
                if pending.stat().st_size < 100:
                    raise ValueError("Historical casting contact sheet could not be assembled.")
                pending.replace(page)
            finally:
                pending.unlink(missing_ok=True)
        result.append((page,len(group)))
    return result


def archive_watermark(db,sid):
    return db.execute("SELECT coalesce(max(rowid),0) FROM video_cast_images WHERE script<>?",(sid,)).fetchone()[0]


def remember(db,entry):
    db.execute("UPDATE video_cast_images SET image_sha=image_sha WHERE script=?",(entry[0],))
    row=db.execute("SELECT image_sha FROM video_cast_images WHERE script=?",(entry[0],)).fetchone()
    if row and row["image_sha"]!=entry[1]:
        raise Collision("This video already has a different reviewed portrait.")
    other=db.execute("SELECT script FROM video_cast_images WHERE script<>? AND image_sha=?",(entry[0],entry[1])).fetchone()
    if other:
        raise Collision("This portrait already belongs to "+other["script"]+".")
    for existing in db.execute("SELECT script,visual_hash FROM video_cast_images WHERE script<>?",(entry[0],)):
        if (int(existing["visual_hash"],16)^int(entry[2],16)).bit_count()<=3:
            raise Collision("This portrait repeats the image from "+existing["script"]+".")
    db.execute("INSERT OR IGNORE INTO video_cast_images VALUES(?,?,?,?)",entry)
    db.execute("INSERT OR IGNORE INTO video_cast_approvals VALUES(?,?)", entry[:2])
