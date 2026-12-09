"""Per-video provider usage. Credits and currency have independent units."""
from pathlib import Path
import json
import math
import time
from urllib.parse import quote
from manual_test import RETIRED_APP_KEYS, require_active_apps

BOOK=Path(__file__).with_name("cost-workbook.json")
HEADERS=["Video ID","Video title","Production date","Language","Delivery status","Higgsfield jobs","Higgsfield credits (reported)","Higgsfield credits (quoted, unconfirmed)","OpenAI research USD","OpenAI writing USD","OpenAI media review USD","Other metered API USD","Known API USD subtotal","Cost basis / exclusions","9:16 video","1:1 video","16:9 video"]
RATES={"gpt-5.4":(2.5,.25,15),"gpt-5-mini":(.25,.025,2)}

def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS model_usage(event TEXT,day TEXT,slot INTEGER,stage TEXT,model TEXT,usd REAL,PRIMARY KEY(event,slot));
    CREATE TABLE IF NOT EXISTS scene_quotes(clip TEXT PRIMARY KEY,credits REAL);
    CREATE TABLE IF NOT EXISTS generation_cost(job TEXT PRIMARY KEY,clip TEXT,quoted REAL,reported REAL);
    CREATE TABLE IF NOT EXISTS cost_rows(sid TEXT PRIMARY KEY,app TEXT,rownum INTEGER,posted INTEGER DEFAULT 0,next_try REAL DEFAULT 0,UNIQUE(app,rownum));
    """)

def record_model(db,scope,result,model):
    day,slots,stage=scope
    usage=result.get("usage") or {};rates=RATES.get(model);usd=None
    if rates and "input_tokens" in usage and "output_tokens" in usage:
        inp=usage["input_tokens"];cached=(usage.get("input_tokens_details") or {}).get("cached_tokens",0)
        high=model=="gpt-5.4" and inp>272000
        search=sum(x.get("type")=="web_search_call" for x in result.get("output",[]))
        usd=((inp-cached)*rates[0]*(2 if high else 1)+cached*rates[1]*(2 if high else 1)+usage["output_tokens"]*rates[2]*(1.5 if high else 1))/1e6+search*.01
    with db:
        db.executemany("INSERT OR IGNORE INTO model_usage VALUES(?,?,?,?,?,?)",[(result["id"],day,i,stage,model,None if usd is None else usd/len(slots)) for i in slots])

def record_job(db,clip,job,reported=None):
    if isinstance(reported,bool) or not isinstance(reported,(int,float)) or not math.isfinite(reported) or reported<0:reported=None
    q=db.execute("SELECT credits FROM scene_quotes WHERE clip=?",(clip,)).fetchone()
    with db:
        db.execute("INSERT INTO generation_cost VALUES(?,?,?,?) ON CONFLICT(job) DO UPDATE SET quoted=coalesce(quoted,excluded.quoted),reported=coalesce(excluded.reported,reported)",(job,clip,q[0] if q else None,reported))

def queue_row(db,sid):
    app=json.loads(db.execute("SELECT body FROM scripts WHERE id=?",(sid,)).fetchone()[0])["appName"]
    db.execute("""INSERT INTO cost_rows(sid,app,rownum) SELECT ?,?,coalesce(max(rownum),1)+1 FROM cost_rows WHERE app=?
                  ON CONFLICT(sid) DO UPDATE SET posted=0,next_try=0""",(sid,app,app))

def cells(db,sid):
    r=db.execute("SELECT day,slot,body,state FROM scripts WHERE id=?",(sid,)).fetchone()
    day,slot,raw,status=r;body=json.loads(raw)
    prices=db.execute("SELECT g.reported,g.quoted FROM generation_cost g JOIN clips c ON c.id=g.clip WHERE c.script=?",(sid,)).fetchall()
    sheet=None
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='character_sheets'").fetchone():
        sheet=db.execute("SELECT charged,quoted FROM character_sheets WHERE script=? AND job IS NOT NULL",(sid,)).fetchone()
        if sheet is not None:
            prices.append(sheet)
    charges=db.execute("SELECT stage,usd FROM model_usage WHERE day=? AND slot=?",(day,slot)).fetchall()
    legacy=day in ("2026-12-04","2026-12-04-hima-ta")
    def amount(stage):
        values=[v for s,v in charges if s==stage]
        if any(v is None for v in values):return ""
        return round(sum(values),8) if values or legacy else ""
    costs=[amount(s) for s in ("research","writing","review")]
    known=sum(x for x in costs if isinstance(x,(int,float)))
    other_stages = {"prompt":"prompt engineering", "subtitles":"English subtitle translation",
                    "roman_subtitles":"Roman-script transcription"}
    other_charges = [usd for stage,usd in charges if stage in other_stages]
    priced_other = [usd for usd in other_charges if usd is not None]
    other = round(sum(priced_other),8) if len(priced_other)==len(other_charges) else ""
    subtotal=round(known+sum(priced_other),8) if charges or legacy else ""
    if other_charges and not priced_other and all(cost=="" for cost in costs):
        subtotal=""
    note=["Credits and USD are separate.", "Local editing and aspect conversions have no external per-export API fee."]
    if sheet is not None:
        basis="reported" if sheet[0] is not None else "quoted"
        value=sheet[0] if sheet[0] is not None else sheet[1]
        note.append(f"Includes one shared character sheet ({value} {basis} Higgsfield credits).")
    if legacy:note.append("Scripts prepared in Codex; subscription, storage, compute and taxes unallocated.")
    if any(q is None and a is None for a,q in prices):note.append("Some generation prices unavailable.")
    if any(q is not None and a is None for a,q in prices):note.append("Higgsfield quote; invoice charge unavailable.")
    if any(usd is not None for _,usd in charges):note.append("USD estimated from response usage and standard rates; shared calls allocated across their script slots.")
    if other_charges:
        names = [name for stage,name in other_stages.items() if any(s==stage for s,_ in charges)]
        note.append("Other metered API USD covers " + " and ".join(names) + ".")
        if other=="":note.append("Some API charges are unavailable. The subtotal includes recorded amounts only.")
    if any(stage=="prompt_subscription" for stage,_ in charges):
        note.append("The signed-in prompt agent incurred no per-call API charge. Its subscription cost is unallocated.")
    if any(stage=="review_subscription" for stage,_ in charges):
        note.append("The signed-in visual reviewer used a subscription. Its per-video cost is unallocated.")
    if any(stage=="subtitles_subscription" for stage,_ in charges):
        note.append("English subtitles were translated using a subscription. Its per-video cost is unallocated.")
    if any(stage=="roman_subtitles_subscription" for stage,_ in charges):
        note.append("Roman subtitles were transcribed using a subscription. Its per-video cost is unallocated.")
    if not legacy and ("" in costs or not charges):note.append("A blank API cost is unavailable or not recorded.")
    urls=dict(db.execute("SELECT script,url FROM drive_deliveries WHERE script=? OR script IN (?,?,?)",(sid,*(sid+"~"+f for f in ("9x16","1x1","16x9")))))
    return [sid,body["title"],day[:10],body.get("language","English"),status,len(prices),
            sum(a for a,q in prices if a is not None) if any(a is not None for a,q in prices) else "",
            sum(q for a,q in prices if a is None and q is not None) if any(a is None and q is not None for a,q in prices) else "",
            *costs,other,subtotal," ".join(note),urls.get(sid+"~9x16",urls.get(sid,"")),urls.get(sid+"~1x1",""),urls.get(sid+"~16x9","")]

def pending(db,selected=None,*,exclude_manual=False):
    if not BOOK.exists():return None
    scope = "AND sid NOT IN (SELECT sid FROM manual_test_scripts)" if exclude_manual else ""
    r=db.execute(f"""SELECT sid FROM cost_rows WHERE posted=0 AND next_try<=?
        AND (? IS NULL OR sid IN (SELECT value FROM json_each(?)))
        AND sid NOT IN (SELECT id FROM scripts WHERE json_extract(body,'$.appKey') IN (SELECT value FROM json_each(?)))
        {scope} ORDER BY rowid LIMIT 1""",
        (time.time(),None if selected is None else 1,json.dumps(selected),json.dumps(sorted(RETIRED_APP_KEYS)))).fetchone()
    if r:
        db.execute("UPDATE cost_rows SET next_try=? WHERE sid=?",(time.time()+120,r[0]))
        return {"action":"cost","script":r[0]}

def sheet_plan(db,sid):
    body=db.execute("SELECT body FROM scripts WHERE id=?",(sid,)).fetchone()
    if body:
        require_active_apps([json.loads(body[0]).get("appKey")])
    book=json.loads(BOOK.read_text("utf-8"))["id"];app,row=db.execute("SELECT app,rownum FROM cost_rows WHERE sid=?",(sid,)).fetchone()
    area=f"'{app}'!A{row}:Q{row}"
    url="https://sheets.googleapis.com/v4/spreadsheets/"+book+"/values/"+quote(area,safe="")
    return {"script":sid,"writeUrl":url+"?valueInputOption=RAW","readUrl":url+"?valueRenderOption=UNFORMATTED_VALUE","body":{"values":[cells(db,sid)]}}

def check(db,sid,readback):
    row=(readback.get("values") or [[]])[0]
    if any(row) and (not row or row[0]!=sid):
        raise ValueError("The cost sheet row has moved. Check its video ID before writing.")
    return sheet_plan(db,sid)

def confirm(db,sid,readback):
    expected=cells(db,sid)
    actual=(readback.get("values") or [[]])[0]
    if actual+[""]*(len(expected)-len(actual))!=expected:raise ValueError("Cost row readback differs from the studio ledger.")
    with db:db.execute("UPDATE cost_rows SET posted=1 WHERE sid=?",(sid,))
    return {"script":sid,"costRowVerified":True}
