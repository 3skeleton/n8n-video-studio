"""Publish saved writing batches independently of video production."""
import json
from urllib.parse import quote

from script_sheet import HEADERS, allocate_rows, insertion_row, script_row
from manual_test import RETIRED_APP_KEYS


def targets(db, scope):
    blocks={}
    for day in scope["days"]:
        cfg=json.loads(db.execute("SELECT brief FROM days WHERE day=?",(day,)).fetchone()[0])
        apps={a["key"]:a for a in cfg.get("apps",[])}
        for sid,raw in db.execute("SELECT id,body FROM scripts WHERE day=? ORDER BY slot",(day,)):
            body=json.loads(raw)
            key=body.get("appKey")
            if not key or key in RETIRED_APP_KEYS or (scope.get("app") and scope["app"]!=key):continue
            name="studio_"+key+"_"+day.replace("-","")
            block=blocks.setdefault(name,{"app":apps[key],"rows":[]})
            block["rows"].append(script_row(sid,body,cfg["language"]))
    return blocks


def read_url(book,names):
    return (f"https://sheets.googleapis.com/v4/spreadsheets/{book}/values:batchGet?valueRenderOption=FORMULA"
            +"".join("&ranges="+quote(name,safe="") for name in names))


def layout(book,blocks,metadata):
    if metadata.get("spreadsheetId")!=book:raise ValueError("Unexpected script workbook.")
    names={r["name"]:r["range"] for r in metadata.get("namedRanges",[])}
    tabs={s["properties"]["title"]:s["properties"] for s in metadata["sheets"]}
    headers=[]
    for name,b in blocks.items():
        a=b["app"];tab=tabs[a["name"]];header="studio_header_"+a["key"]
        if names.get(header,{}).get("sheetId",0)!=tab["sheetId"] or header not in names:
            raise ValueError("Missing script header on "+a["name"])
        if name in names:
            r=names[name]
            if (r.get("sheetId",0)!=tab["sheetId"] or r.get("startColumnIndex",0)!=0 or r.get("endColumnIndex")!=len(HEADERS)
                or r["endRowIndex"]-r.get("startRowIndex",0)!=a["videos"]):
                raise ValueError("Check the reserved script rows on "+a["name"])
        if header not in headers:headers.append(header)
    return tabs,names,headers


def values(book,labels,readback):
    ranges=readback.get("valueRanges",[])
    if readback.get("spreadsheetId")!=book or len(labels)!=len(ranges):
        raise ValueError("Sheets did not return all requested script ranges.")
    return {key:r.get("values",[]) for key,r in zip(labels,ranges)}


def cell_update(sheet,row,col,items):
    return {"updateCells":{"start":{"sheetId":sheet,"rowIndex":row,"columnIndex":col},
            "rows":[{"values":[{"userEnteredValue":{"stringValue":v}} for v in items]}],"fields":"userEnteredValue"}}


def reconcile(db,book,blocks,metadata,readback):
    tabs,names,headers=layout(book,blocks,metadata)
    actual=values(book,headers+[n for n in blocks if n in names],readback)
    if any(actual[h]!=[HEADERS] for h in headers):raise ValueError("Review the script column headers.")
    requests=[]
    # Update existing rows before inserting rows on any tab. Match by ID so sorting is safe.
    for name,b in blocks.items():
        if name not in names:continue
        r=names[name];start=r.get("startRowIndex",0);sheet=r.get("sheetId",0)
        expected={row[0]:row for row in b["rows"]}
        grid=actual[name]+[[]]*(b["app"]["videos"]-len(actual[name]))
        empty=[];seen=set()
        for offset,row in enumerate(grid):
            if not any(row):empty.append(start+offset);continue
            sid=row[0]
            if sid not in expected or sid in seen:raise ValueError(f"Unexpected or duplicate script ID on {b['app']['name']} row {start+offset+1}.")
            seen.add(sid);old=db.execute("SELECT cells FROM script_sync_history WHERE book=? AND sid=?",(book,sid)).fetchone()
            prior=json.loads(old[0]) if old else None
            for col,(live,want) in enumerate(zip(row+[""]*(len(HEADERS)-len(row)),expected[sid])):
                if live==want:continue
                if live!="" and (prior is None or live!=prior[col]):
                    raise ValueError(f"Review the sheet edit at {b['app']['name']}!{chr(65+col)}{start+offset+1} for {sid}.")
                requests.append(cell_update(sheet,start+offset,col,[want]))
        missing=[row for sid,row in expected.items() if sid not in seen]
        if len(missing)>len(empty):raise ValueError("The script block has too few free rows.")
        for pos,row in zip(empty,missing):requests.append(cell_update(sheet,pos,0,row))
    for name,b in blocks.items():
        if name in names:continue
        app=b["app"];tab=tabs[app["name"]];sheet=tab["sheetId"];cap=tab["gridProperties"]["rowCount"]
        pos=insertion_row(sheet,names);count=app["videos"]
        new=allocate_rows(sheet,pos,count,cap);requests.extend(new)
        tab["gridProperties"]["rowCount"]+=sum(v.get("appendDimension",{}).get("length",0) for v in new)+sum(count for v in new if "insertDimension" in v)
        for row_index,row in enumerate(b["rows"],pos):requests.append(cell_update(sheet,row_index,0,row))
        area={"sheetId":sheet,"startRowIndex":pos,"endRowIndex":pos+count,"startColumnIndex":0,"endColumnIndex":len(HEADERS)}
        requests.extend([{"addNamedRange":{"namedRange":{"name":name,"range":area}}},
                         {"repeatCell":{"range":area,"cell":{"userEnteredFormat":{"wrapStrategy":"WRAP","verticalAlignment":"TOP"}},"fields":"userEnteredFormat(wrapStrategy,verticalAlignment)"}},
                         {"autoResizeDimensions":{"dimensions":{"sheetId":sheet,"dimension":"ROWS","startIndex":pos,"endIndex":pos+len(b["rows"])}}}])
        names[name]=area
    return {"needsWrite":bool(requests),"writeUrl":f"https://sheets.googleapis.com/v4/spreadsheets/{book}:batchUpdate",
            "body":{"requests":requests},"readUrl":read_url(book,list(blocks))}


def confirm(db,book,blocks,readback):
    actual=values(book,list(blocks),readback)
    for name,b in blocks.items():
        rows=[r+[""]*(len(HEADERS)-len(r)) for r in actual[name] if any(r)]
        if sorted(rows)!=sorted(b["rows"]):raise ValueError("Script readback differs on "+b["app"]["name"])
    with db:
        db.executemany("INSERT OR REPLACE INTO script_sync_history VALUES(?,?,?)",
                       [(book,r[0],json.dumps(r,ensure_ascii=False)) for b in blocks.values() for r in b["rows"]])
    return {"verifiedScripts":sum(len(b["rows"]) for b in blocks.values()),"tabs":list(dict.fromkeys(b["app"]["name"] for b in blocks.values()))}
