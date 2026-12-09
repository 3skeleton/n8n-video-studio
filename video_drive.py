"""Stable Google Drive resource IDs and verified MP4 delivery for the n8n worker."""
import hashlib
import json
import re
import video_costs
from manual_test import require_active_apps


FOLDER = "application/vnd.google-apps.folder"


def init(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS drive_ids(account TEXT, resource TEXT, google_id TEXT NOT NULL UNIQUE,
            PRIMARY KEY(account, resource));
        CREATE TABLE IF NOT EXISTS drive_retries(script TEXT PRIMARY KEY, next_try REAL);
        CREATE TABLE IF NOT EXISTS drive_deliveries(script TEXT PRIMARY KEY, file_id TEXT, url TEXT, checksum TEXT);
    """)


def asset_id(token):
    sid,_,fmt=token.partition("~")
    if fmt and fmt not in ("9x16","1x1","16x9"):raise ValueError("Unknown video format.")
    return sid,fmt

def next_asset(db,sid,output=None):
    body=json.loads(db.execute("SELECT body FROM scripts WHERE id=?",(sid,)).fetchone()[0])
    options=[sid+"~"+f for f in ("9x16","1x1","16x9")] if body.get("editProfile")=="performance-v2" else [sid]
    for token in options:
        receipt=db.execute("SELECT checksum FROM drive_deliveries WHERE script=?",(token,)).fetchone()
        if not receipt or (output is not None and checksum(final_path(db,output,token))!=receipt[0]):
            return token
    return None

def final_path(db, output, sid):
    sid,fmt=asset_id(sid)
    script = db.execute("SELECT day,state FROM scripts WHERE id=?", (sid,)).fetchone()
    if not script or script["state"] not in ("rendered", "delivered"):
        raise ValueError("Waiting for the finished video.")
    path = output / script["day"] / sid / (f"final-{fmt}.mp4" if fmt else "final.mp4")
    if not path.is_file() or not path.stat().st_size:
        raise ValueError("The finished MP4 is missing.")
    return path


def checksum(path):
    digest = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def day_resource(day,body):
    return ("app/"+body["appKey"]+"/" if body.get("appKey") else "")+"day/"+day


def plan(db, output, account, supplied, sid=None, apps=()):
    resources = ["root"]
    if sid:
        base,fmt=asset_id(sid)
        script = db.execute("SELECT day,body FROM scripts WHERE id=?", (base,)).fetchone()
        if not script:
            raise ValueError("Waiting for the finished video.")
        body=json.loads(script["body"])
        require_active_apps([body.get("appKey")])
        path = final_path(db, output, sid)
        if body.get("appKey"):
            resources.append("app/"+body["appKey"])
        day_key=day_resource(script["day"],body)
        resources.extend([day_key,"file/"+sid])
    else:
        require_active_apps(app["key"] for app in apps)
        resources.extend("app/"+app["key"] for app in apps)
    if len(supplied)<len(resources) or len(set(supplied))!=len(supplied) or any(
            not isinstance(value,str) or not re.fullmatch(r"[\w-]+",value,re.ASCII) for value in supplied):
        raise ValueError("Google did not return the requested file IDs.")
    ids = {}
    with db:
        for key, fresh in zip(resources, supplied):
            db.execute("INSERT INTO drive_ids VALUES(?,?,?) ON CONFLICT(account,resource) DO NOTHING",
                       (account,key,fresh))
            ids[key]=db.execute("SELECT google_id FROM drive_ids WHERE account=? AND resource=?",
                                  (account,key)).fetchone()[0]
    root={"id":ids["root"],"name":"Studio Videos","mimeType":FOLDER}
    result = {"root":root}
    def folder(app_key,name):
        return {"id":ids["app/"+app_key],"name":name,"mimeType":FOLDER,"parents":[root["id"]]}
    if sid:
        app_folder=folder(body["appKey"],body["appName"]) if body.get("appKey") else root
        title = " ".join(body["title"].split())
        title = re.sub(r'[/\\:*?"<>|]', "-", title)[:100].rstrip()
        result.update(appFolder=app_folder,dayFolder={"id":ids[day_key],"name":script["day"],"mimeType":FOLDER,"parents":[app_folder["id"]]},
                      file={"id":ids["file/"+sid],"name":f"{base} - {title}{' - '+fmt if fmt else ''}.mp4","mimeType":"video/mp4","parents":[ids[day_key]]},
                      script=sid, size=str(path.stat().st_size), md5=checksum(path))
    else:
        result["appFolders"]=[folder(a["key"],a["name"]) for a in apps]
    return result


def confirm(db, output, account, sid, file):
    path = final_path(db, output, sid)
    base,_=asset_id(sid)
    row = db.execute("SELECT day,body FROM scripts WHERE id=?",(base,)).fetchone()
    day_key=day_resource(row["day"],json.loads(row["body"]))
    reserved = dict(db.execute("SELECT resource,google_id FROM drive_ids WHERE account=? AND resource IN (?,?)",
                               (account,day_key,"file/"+sid)).fetchall())
    digest = checksum(path)
    url = file.get("webViewLink", "")
    if (file.get("id") != reserved.get("file/"+sid) or not reserved.get("file/"+sid)
            or file.get("parents") != [reserved.get(day_key)] or file.get("trashed") is not False
            or file.get("mimeType") != "video/mp4" or file.get("md5Checksum") != digest
            or file.get("size") != str(path.stat().st_size) or not url.startswith("https://drive.google.com/")):
        raise ValueError("Drive has not confirmed the complete MP4 in the designated folder.")
    with db:
        db.execute("INSERT OR REPLACE INTO drive_deliveries VALUES(?,?,?,?)",(sid,file["id"],url,digest))
        complete=next_asset(db,base,output) is None
        if complete:
            db.execute("UPDATE scripts SET state='delivered' WHERE id=?",(base,))
            if json.loads(row["body"]).get("appName"):video_costs.queue_row(db,base)
        db.execute("DELETE FROM drive_retries WHERE script=?",(base,))
    return {"script":base,"googleDriveVideo":url,"delivered":complete}
