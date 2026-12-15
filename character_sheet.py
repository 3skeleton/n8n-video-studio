"""Prepare one paid casting sheet per approved ad and one clean portrait for Omni."""
import json
import math
import hashlib
from pathlib import Path
import shutil
import subprocess
import time
import urllib.request
from urllib.parse import parse_qs, urlsplit

from editor import MediaRedirect, media_url
import cast_history

MODEL = "gpt_image_2_6"
IMAGE_RESOLUTION = "4k"
IMAGE_QUALITY = "high"
UPLOAD_VERSION = "presigned-put-v3"


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS character_sheets(
        script TEXT PRIMARY KEY, body_sha TEXT NOT NULL, prompt TEXT NOT NULL,
        phase TEXT NOT NULL, owner_clip TEXT, lease REAL, job TEXT, quoted REAL,
        charged REAL, media_id TEXT, workspace TEXT, note TEXT)""")
    cast_history.init(db)


def image_args(prompt):
    aspect = "9:16" if prompt.startswith("Single 9:16 creator portrait.") else "3:2"
    return {"params":{"model":MODEL,"aspect_ratio":aspect,"resolution":IMAGE_RESOLUTION,"quality":IMAGE_QUALITY,
                      "output_format":"jpeg","count":1,"prompt":prompt}}


def binary(name):
    bundled = Path(__file__).resolve().parents[1]/".tools/ffmpeg/ffmpeg-8.0.1-essentials_build/bin"/(name+".exe")
    return str(bundled) if bundled.is_file() else shutil.which(name) or name


def extract_portrait(sheet, portrait):
    info = json.loads(subprocess.check_output([binary("ffprobe"),"-v","error","-select_streams","v:0",
        "-show_entries","stream=width,height,codec_name","-of","json",str(sheet)],timeout=20))["streams"][0]
    w,h = info["width"],info["height"]
    if info["codec_name"]=="mjpeg" and w>=2160 and h>=3840 and abs(w/h-9/16)<.002:
        shutil.copyfile(sheet,portrait)
        return
    if info["codec_name"] not in ("png","mjpeg","webp") or not (1.4 < w/h < 1.6 and 720 <= h <= 4096):
        raise ValueError("Expected a landscape 3:2 casting sheet with three portrait panels.")
    # The generated divider can sit left of the requested one-third mark.
    panel_width = w // 3
    left = max(2, panel_width // 128)
    right = panel_width - max(4, panel_width // 16)
    nominal_unit = min(panel_width // 9, h // 16)
    unit = min((right - left) // 9, nominal_unit)
    width,height = 9*unit,16*unit
    x = left + (right - left - width) // 2
    # Keep the top of the intended portrait so overhead cues survive the inset.
    y = (h - 16 * nominal_unit) // 2
    crop = f"crop={width}:{height}:{x}:{y}:exact=1"
    temp = portrait.with_suffix(".part.jpg")
    subprocess.run([binary("ffmpeg"),"-v","error","-y","-i",str(sheet),"-vf",crop,
                    "-frames:v","1","-q:v","2",str(temp)],check=True,timeout=40,capture_output=True)
    temp.replace(portrait)


def save_frames(url, folder):
    folder.mkdir(parents=True,exist_ok=True)
    sheet, portrait = folder/"character-sheet.jpg", folder/"character-start.jpg"
    if not sheet.is_file():
        pending = folder/"character-sheet.part"
        with urllib.request.build_opener(MediaRedirect()).open(media_url(url),timeout=90) as source:
            raw = source.read(24*1024*1024+1)
        if len(raw)>24*1024*1024:
            raise ValueError("Character image exceeds 24 MB.")
        pending.write_bytes(raw)
        extract_portrait(pending,portrait)
        pending.replace(sheet)
    elif not portrait.is_file():
        extract_portrait(sheet,portrait)
    return portrait


def put_portrait(upload, path):
    url = urlsplit(upload.get("upload_url",""))
    domains = ("amazonaws.com","cloudflarestorage.com","storage.googleapis.com","higgsfield.ai",
               "higgs.ai","higgsfield.io","cloudfront.net","blob.core.windows.net")
    host = url.hostname or ""
    if (url.scheme!="https" or url.username or url.password or url.port not in (None,443)
            or not any(host==d or host.endswith("."+d) for d in domains)
            or upload.get("content_type")!="image/jpeg" or upload.get("method","").upper()!="PUT"):
        raise ValueError("Unexpected Higgsfield upload destination or image content type.")
    body = path.read_bytes()
    expected = {"host":url.netloc.lower(), "content-type":"image/jpeg",
                "content-length":str(len(body)), "if-none-match":"*"}
    signed = set()
    for key, values in parse_qs(url.query,keep_blank_values=True).items():
        if key.lower() in ("x-amz-signedheaders","x-goog-signedheaders"):
            for value in values:
                signed.update(h.strip().lower() for h in value.split(";"))
    if not signed.issubset(expected):
        raise ValueError("Unsupported signed header in the Higgsfield portrait upload.")
    headers = {"Content-Type":"image/jpeg"}
    supplied = upload.get("headers", {})
    if not isinstance(supplied, dict):
        raise ValueError("Invalid portrait upload headers.")
    for key, value in supplied.items():
        name = str(key).lower()
        if name not in expected or value != expected[name]:
            raise ValueError("Unexpected portrait upload header or value.")
        signed.add(name)
    # The storage URL can sign this precondition even when its example curl omits it.
    # urllib supplies Host and Content-Length from the approved URL and these same bytes.
    if "if-none-match" in signed:
        headers["If-None-Match"] = "*"
    curl = shutil.which("curl.exe")
    if curl:
        # Use the provider's prescribed PUT client on Windows. A presigned URL is
        # passed over stdin so it is not exposed in the process command line.
        config = "url = " + json.dumps(url.geturl()) + "\n"
        arguments = [curl,"--disable","--silent","--show-error","--globoff","--max-time","60",
                     "--request","PUT","--upload-file",str(path),"--write-out","\n%{http_code}","--config","-"]
        for name,value in headers.items():
            arguments.extend(("--header",f"{name}: {value}"))
        try:
            response = subprocess.run(arguments,input=config.encode(),capture_output=True,timeout=65)
        except (OSError, subprocess.TimeoutExpired):
            raise ValueError("The Higgsfield portrait upload failed; a fresh upload URL can be requested.") from None
        status = response.stdout.rsplit(b"\n",1)[-1]
        if response.returncode == 0 and status in (b"200",b"201",b"204"):
            return
        if len(status)==3 and status.isdigit() and status != b"000":
            raise ValueError(f"The portrait upload returned HTTP {int(status)}. Request a fresh upload slot.")
        raise ValueError("The Higgsfield portrait upload failed; a fresh upload URL can be requested.")
    request=urllib.request.Request(url.geturl(),data=body,method="PUT",headers=headers)
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args):
            return None
    try:
        with urllib.request.build_opener(NoRedirect()).open(request,timeout=60) as reply:
            if reply.status not in (200,201,204):
                raise ValueError("Higgsfield did not accept the portrait.")
    except urllib.error.HTTPError as exc:
        raise ValueError(f"The portrait upload returned HTTP {exc.code}. Request a fresh upload slot.") from None
    except OSError:
        raise ValueError("The Higgsfield portrait upload failed; a fresh upload URL can be requested.") from None


def step(data, kind, args=None):
    return {"clip":data["clip"],"lease":data["lease"],"kind":kind,"args":args or {}}


def wait(db,data,seconds=8):
    db.execute("UPDATE clips SET next_check=? WHERE id=? AND state='quoting' AND next_check=?",
               (time.time()+seconds,data["clip"],data["lease"]))
    return step(data,"wait")


def hold(db,script,data,note):
    db.execute("UPDATE scripts SET state='needs_review' WHERE id=?",(script,))
    db.execute("UPDATE clips SET note=? WHERE id=?",(note,data["clip"]))
    db.execute("UPDATE character_sheets SET note=? WHERE script=?",(note,script))
    return {**step(data,"wait"),"status":"needs_review","reason":note}


def next_step(db,row,data,body_sha,prompt):
    sid = row["sid"]
    db.execute("INSERT OR IGNORE INTO character_sheets(script,body_sha,prompt,phase) VALUES(?,?,?,'quote')",
               (sid,body_sha,prompt))
    ref = db.execute("SELECT * FROM character_sheets WHERE script=?",(sid,)).fetchone()
    if ref["body_sha"] != body_sha:
        return hold(db,sid,data,"The approved script changed after casting. Review its reference before generating.")
    for field in ("job","media_id"):
        owner=cast_history.resource_owner(db,sid,field,ref[field])
        if owner:
            return hold(db,sid,data,"The casting reference already belongs to another video ("+owner+").")
    if ref["phase"]=="ready":
        if not db.execute("SELECT 1 FROM video_cast_approvals WHERE script=?", (sid,)).fetchone():
            return hold(db,sid,data,"Review this video's fresh portrait, outfit and set before using the reference.")
        return {"kind":"video","media":ref["media_id"]}
    same = ref["owner_clip"]==data["clip"] and ref["lease"]==data["lease"]
    if not same and (ref["lease"] or 0)>time.time():
        return wait(db,data)
    if ref["phase"]=="submitting":
        if same and ref["lease"]>time.time():
            return step(data,"wait")
        return hold(db,sid,data,"Image submission has no saved job receipt. Reconcile the Higgsfield image job before retrying.")
    db.execute("UPDATE character_sheets SET owner_clip=?,lease=? WHERE script=?",(data["clip"],data["lease"],sid))
    if ref["phase"]=="quote":
        db.execute("UPDATE character_sheets SET prompt=? WHERE script=?", (prompt,sid))
        return step(data,"sheetQuote",image_args(prompt))
    if ref["phase"]=="poll":
        return step(data,"sheetPoll",{"jobs":[{"index":0,"job_id":ref["job"]}],"timeout_seconds":0})
    if ref["phase"]=="upload":
        return step(data,"sheetUpload",{"filename":sid+"-character-start.jpg","content_type":"image/jpeg"})
    if ref["phase"]=="confirm":
        args={"type":"image","media_id":ref["media_id"]}
        if ref["workspace"]:
            args["workspace_id"]=ref["workspace"]
        return step(data,"sheetConfirm",args)
    raise ValueError("Unknown character-sheet state.")


def credits(value):
    return value if type(value) in (int,float) and math.isfinite(value) and value>=0 else None


def owned(db,sid,data,phase):
    ref = db.execute("SELECT * FROM character_sheets WHERE script=? AND owner_clip=? AND lease=?",
                     (sid,data["clip"],data["lease"])).fetchone()
    if ref is None or ref["phase"]!=phase:
        raise ValueError("The character-sheet response belongs to a different step or lease.")
    return ref


def advance(db,root,row,data,event,result,verdict=None):
    sid = row["sid"]
    phases={"quoted":"quote","submitted":"submitting","polled":"poll","uploaded":"upload","confirmed":"confirm"}
    ref = owned(db,sid,data,phases[event])
    changed = hashlib.sha256(row["body"].encode("utf-8")).hexdigest() != ref["body_sha"]
    change_note = "The approved script changed during casting. Review the reference before continuing."
    if changed and event!="submitted":
        return hold(db,sid,data,change_note)
    folder=root/row["day"]/sid
    if event=="quoted":
        price=credits(result.get("cost",{}).get("credits_exact"))
        if price is None or not result.get("quote_ref"):
            raise ValueError("Character-sheet quote unavailable.")
        expected=image_args(ref["prompt"])["params"]
        adjustments=result.get("adjustments") or {}
        prepared=result.get("prepared_params") or {}
        for field in ("model","aspect_ratio","resolution","quality","output_format","count"):
            adjusted=adjustments.get(field,{}).get("used",expected[field])
            if adjusted != expected[field] or prepared.get(field,expected[field]) != expected[field]:
                return hold(db,sid,data,f"The image quote changed the required {field}. Review the GPT Image settings.")
        db.execute("UPDATE character_sheets SET phase='submitting',quoted=? WHERE script=?",(price,sid))
        return step(data,"sheetSubmit",{"params":{"ref":result["quote_ref"]}})
    if event=="submitted":
        jobs=result.get("results") or []
        if len(jobs)!=1 or not jobs[0].get("id"):
            note=(result.get("unlim_choice") or {}).get("message") or result.get("error") or "Check the character-image job receipt in Higgsfield."
            return hold(db,sid,data,str(note)[:500])
        job=jobs[0]
        owner=cast_history.resource_owner(db,sid,"job",job["id"])
        if owner:
            return hold(db,sid,data,"Higgsfield returned the image job belonging to "+owner+".")
        charge=credits((job.get("payment") or {}).get("credits"))
        if charge is None:
            charge=credits(job.get("credits_charged"))
        db.execute("UPDATE character_sheets SET phase='poll',job=?,charged=?,owner_clip=NULL,lease=NULL WHERE script=?",
                   (job["id"],charge,sid))
        if changed:
            return hold(db,sid,data,change_note)
        return wait(db,data)
    if event=="polled":
        jobs=result.get("jobs") or []
        if len(jobs)!=1 or jobs[0].get("job_id")!=ref["job"]:
            raise ValueError("Character-image job receipt mismatch.")
        job=jobs[0]
        if job["status"]=="completed" and job.get("result_url") and job.get("type","image")=="image":
            if verdict is None:
                raise ValueError("The casting sheet needs a visual review before uploading.")
            if not verdict["approved"]:
                return hold(db,sid,data,"Character reference needs review: "+verdict["reason"][:400])
            db.execute("UPDATE character_sheets SET phase='upload' WHERE script=?",(sid,))
            return step(data,"sheetUpload",{"filename":sid+"-character-start.jpg","content_type":"image/jpeg"})
        if job["status"] in ("completed","failed","canceled","nsfw","ip_detected") or (job["status"]=="lookup_failed" and not job.get("retryable")):
            return hold(db,sid,data,"Higgsfield character sheet: "+str(job.get("error") or job["status"])[:400])
        db.execute("UPDATE character_sheets SET lease=NULL,owner_clip=NULL WHERE script=?",(sid,))
        return wait(db,data)
    if event=="uploaded":
        uploads=result.get("uploads") or []
        if len(uploads)!=1 or not uploads[0].get("media_id"):
            raise ValueError("Higgsfield did not return a portrait upload slot.")
        upload=uploads[0]
        owner=cast_history.resource_owner(db,sid,"media_id",upload["media_id"])
        if owner:
            return hold(db,sid,data,"Higgsfield returned the portrait belonging to "+owner+".")
        portrait=folder/"character-start.jpg"
        approved=db.execute("SELECT image_sha FROM video_cast_approvals WHERE script=?", (sid,)).fetchone()
        if not approved or approved["image_sha"]!=hashlib.sha256(portrait.read_bytes()).hexdigest():
            return hold(db,sid,data,"The upload must match this video's reviewed original portrait.")
        put_portrait(upload,portrait)
        db.execute("UPDATE character_sheets SET phase='confirm',media_id=?,workspace=? WHERE script=?",
                   (upload["media_id"],upload.get("workspace_id"),sid))
        args={"type":"image","media_id":upload["media_id"]}
        if upload.get("workspace_id"):
            args["workspace_id"]=upload["workspace_id"]
        return step(data,"sheetConfirm",args)
    items=result.get("results") or []
    owner=cast_history.resource_owner(db,sid,"media_id",ref["media_id"])
    if owner:
        return hold(db,sid,data,"The confirmed portrait already belongs to "+owner+".")
    if len(items)!=1 or items[0].get("media_id")!=ref["media_id"] or items[0].get("type","image")!="image" or items[0].get("status","").lower() not in ("confirmed","completed","ready","success","uploaded"):
        raise ValueError("Higgsfield has not confirmed the uploaded character portrait.")
    db.execute("UPDATE character_sheets SET phase='ready',owner_clip=NULL,lease=NULL WHERE script=?",(sid,))
    return wait(db,data,0)
