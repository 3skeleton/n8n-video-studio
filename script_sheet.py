"""Build a dated Google Sheets export and verify its contents before clip production."""
import re
import secrets
from urllib.parse import quote, urlsplit
from screenwriter import test_note


HEADERS = ["Script ID", "Title", "Hook", "Full script", "Scene directions",
           "Call to action", "Sources", "Language"]

REVIEW_BEATS = {
    "Hindi": ("हुक", "मुख्य बात", "अगला कदम"),
    "Tamil": ("தொடக்கம்", "முக்கியக் கருத்து", "அடுத்த படி"),
    "Telugu": ("ప్రారంభం", "ముఖ్య విషయం", "తదుపరి అడుగు"),
    "Kannada": ("ಆರಂಭ", "ಮುಖ್ಯ ವಿಷಯ", "ಮುಂದಿನ ಹೆಜ್ಜೆ"),
    "Malayalam": ("തുടക്കം", "പ്രധാന കാര്യം", "അടുത്ത പടി"),
    "English": ("Hook", "Body", "Call to action"),
}


def workbook_id(value):
    value = value.strip()
    if re.fullmatch(r"[A-Za-z0-9_-]+", value):
        return value
    url = urlsplit(value)
    match = re.match(r"^/spreadsheets/(?:u/\d+/)?d/([A-Za-z0-9_-]+)(?:/|$)", url.path)
    if url.scheme == "https" and url.netloc == "docs.google.com" and match:
        return match[1]
    raise ValueError("Add the destination Google Sheet link to googleSheetUrl in brief.json.")


def script_row(script_id, body, language):
    language=body.get("language",language)
    reference = body.get("houseReference", {})
    dialogue = "\n\n".join(scene["spoken"] for scene in body["scenes"])
    if body.get("story"):
        beats = (body["hook"], body["story"], body["cta"])
        if reference.get("sourceBeatOrder") and language in REVIEW_BEATS:
            dialogue = "\n\n".join(f"{label} — {line}" for label, line in zip(REVIEW_BEATS[language], beats))
        elif language == "Hindi":
            labels = ("हुक", "कहानी", "अगला कदम")
            dialogue = "\n\n".join(f"{label} — {line}" for label, line in zip(labels, beats))
        else:
            dialogue = "\n\n".join(beats)
    directions = "\n\n".join(f"{index}. {scene['visual']}" for index, scene in enumerate(body["scenes"], 1))
    if body.get("painPoint"):
        directions="Pain point: "+body["painPoint"]+"\nEmotion: "+body.get("emotion","")+"\n\n"+directions
    if body.get("writerReferenceEdition"):
        directions=(f"Feature demonstrated — {body['featureProofLine']}\n"
                    f"Situation — {body['creativePremise']}\n\n"+directions)
    elif body.get("ctaGuidanceVersion") and body.get("mainFeature"):
        directions=(f"Feature demonstrated in the dialogue — {body['mainFeature']}\n"
                    f"Current campaign guidance — {body['ctaGuidanceVersion']}\n"
                    f"Historical campaign guide — {body['featureGuide']}, p. {body['featureGuidePage']}\n"
                    f"Situation — {body['creativePremise']}\n\n"+directions)
    elif body.get("mainFeature"):
        directions=(f"Main feature: {body['mainFeature']} (campaign guide p. {body['featureGuidePage']})\n"
                    f"Situation: {body['creativePremise']}\nFeature in the dialogue: {body['featureProofLine']}\n\n"+directions)
    if body.get("castBrief"):
        directions+=f"\n\nFictional cast: {body['castBrief']}"
        if body.get("researchRecord") and "metaGuidePage" in body:
            directions+=f"\nMeta research: {body['researchRecord']}, p. {body['metaGuidePage']}."
    if reference.get("scope") == "app":
        directions += f"\nHouse video reference: {reference['file']}\nWriting cue: {reference['writingCue']}"
    elif reference.get("scope") == "portfolio" and reference.get("file"):
        directions += f"\nPortfolio writing technique from {reference['referenceApp']}/{reference['file']}: {reference['writingCue']}"
    if note := test_note(body):
        directions += "\n\n" + note
    return [script_id, body["title"], body["hook"], dialogue, directions,
            body["cta"], "\n".join(body["sourceUrls"]), language]


def tab_title(day):
    return f"Scripts {day}"


def export_plan(book, day, metadata, rows):
    if metadata.get("spreadsheetId") != book:
        raise ValueError("The selected Google workbook does not match the configured destination.")
    tabs = [sheet["properties"] for sheet in metadata["sheets"]]
    title = tab_title(day)
    a1 = f"'{title}'!A1:H{len(rows)}"
    endpoint = f"https://sheets.googleapis.com/v4/spreadsheets/{book}"
    plan = {"day": day, "spreadsheetId": book, "needsWrite": False,
            "readUrl": f"{endpoint}/values:batchGet?ranges={quote(a1, safe='')}&valueRenderOption=UNFORMATTED_VALUE"}
    if any(tab["title"] == title for tab in tabs):
        return plan

    used = {tab["sheetId"] for tab in tabs}
    sheet_id = secrets.randbelow(2**31 - 1)
    while sheet_id in used:
        sheet_id = secrets.randbelow(2**31 - 1)
    requests = create_tab(sheet_id,title,rows,max(200,len(rows)))
    plan.update(needsWrite=True, writeUrl=endpoint+":batchUpdate", body={"requests": requests})
    return plan


def create_tab(sheet_id,title,rows,capacity):
    area = {"sheetId": sheet_id, "startRowIndex": 0, "endRowIndex": len(rows),
            "startColumnIndex": 0, "endColumnIndex": len(HEADERS)}
    requests = [
        {"addSheet": {"properties": {"sheetId": sheet_id, "title": title,
          "gridProperties": {"rowCount": capacity, "columnCount": len(HEADERS),
                             "frozenRowCount": 1, "frozenColumnCount": 1}}}},
        {"updateCells": {"range": area, "fields": "userEnteredValue",
          "rows": [{"values": [{"userEnteredValue": {"stringValue": cell}} for cell in row]} for row in rows]}},
        {"repeatCell": {"range": area, "cell": {"userEnteredFormat": {
          "wrapStrategy": "WRAP", "verticalAlignment": "TOP"}}, "fields": "userEnteredFormat"}},
        {"repeatCell": {"range": {**area, "endRowIndex": 1}, "cell": {"userEnteredFormat": {
          "backgroundColor": {"red": 0.93, "green": 0.94, "blue": 0.95},
          "textFormat": {"bold": True}}}, "fields": "userEnteredFormat(backgroundColor,textFormat)"}},
        {"setBasicFilter": {"filter": {"range": area}}},
    ]
    for i, width in enumerate((148, 245, 286, 410, 410, 230, 235, 102)):
        requests.append({"updateDimensionProperties": {"range": {"sheetId": sheet_id,
            "dimension": "COLUMNS", "startIndex": i, "endIndex": i+1},
            "properties": {"pixelSize": width}, "fields": "pixelSize"}})
    requests.append({"autoResizeDimensions": {"dimensions": {"sheetId": sheet_id,
        "dimension": "ROWS", "startIndex": 0, "endIndex": len(rows)}}})
    return requests


def metadata_url(book):
    return (f"https://sheets.googleapis.com/v4/spreadsheets/{book}?fields=spreadsheetId,"
            "sheets(properties(sheetId,title,gridProperties(rowCount,columnCount))),namedRanges(name,range)")

def insertion_row(sheet_id, named_ranges):
    end=1
    for first,last in sorted((r.get("startRowIndex",0),r["endRowIndex"])
                             for name,r in named_ranges.items() if name.startswith("studio_")
                             and r.get("sheetId",0)==sheet_id and "endRowIndex" in r):
        if first>end:break
        end=max(end,last)
    return end

def allocate_rows(sheet_id,start,count,capacity):
    if start==capacity:
        return [{"appendDimension":{"sheetId":sheet_id,"dimension":"ROWS","length":count}}]
    requests=[]
    if start+count>capacity:
        requests.append({"appendDimension":{"sheetId":sheet_id,"dimension":"ROWS","length":start+count-capacity}})
    requests.append({"insertDimension":{"range":{"sheetId":sheet_id,"dimension":"ROWS",
                     "startIndex":start,"endIndex":start+count},"inheritFromBefore":False}})
    return requests


def app_export(book, apps, metadata, day=None, groups=None):
    if metadata.get("spreadsheetId") != book:
        raise ValueError("Google returned a different workbook.")
    tabs = {s["properties"]["title"]:s["properties"] for s in metadata["sheets"]}
    names = {r["name"]:r["range"] for r in metadata.get("namedRanges",[])}
    used = {t["sheetId"] for t in tabs.values()}
    requests, read_ranges = [], []
    for app in apps:
        title,key=app["name"],app["key"]
        header_name="studio_header_"+key
        tab=tabs.get(title)
        if tab is None:
            if header_name in names:
                raise ValueError(f"The {title} tab has been renamed. Restore its name before continuing.")
            sheet_id=secrets.randbelow(2**31-1)
            while sheet_id in used:
                sheet_id=secrets.randbelow(2**31-1)
            used.add(sheet_id)
            tab_requests=create_tab(sheet_id,title,[HEADERS],2)
            for req in tab_requests:
                if "setBasicFilter" in req:
                    req["setBasicFilter"]["filter"]["range"]={"sheetId":sheet_id,"startColumnIndex":0,"endColumnIndex":8}
            requests.extend(tab_requests)
            header={"sheetId":sheet_id,"startRowIndex":0,"endRowIndex":1,"startColumnIndex":0,"endColumnIndex":8}
            requests.append({"addNamedRange":{"namedRange":{"name":header_name,"range":header}}})
            capacity=2
        else:
            sheet_id=tab["sheetId"]
            header=names.get(header_name,{})
            if header.get("sheetId")!=sheet_id or header.get("endRowIndex")!=1:
                raise ValueError(f"A tab named {title} already exists without its studio header. Rename the existing tab to preserve it.")
            capacity=tab["gridProperties"]["rowCount"]
        read_ranges.append(header_name)
        if day is None:
            continue
        rows=groups[key]
        block_name="studio_"+key+"_"+day.replace("-","")
        read_ranges.append(block_name)
        if block_name in names:
            block=names[block_name]
            if block["sheetId"]!=sheet_id or block["endRowIndex"]-block.get("startRowIndex",0)!=len(rows):
                raise ValueError(f"The saved daily range for {title} has moved or changed size.")
            continue
        next_row=insertion_row(sheet_id,names)
        area={"sheetId":sheet_id,"startRowIndex":next_row,"endRowIndex":next_row+len(rows),
              "startColumnIndex":0,"endColumnIndex":8}
        requests.extend(allocate_rows(sheet_id,next_row,len(rows),capacity))
        requests.extend([
            {"updateCells":{"range":area,"fields":"userEnteredValue,userEnteredFormat",
                "rows":[{"values":[{"userEnteredValue":{"stringValue":cell},
                  "userEnteredFormat":{"wrapStrategy":"WRAP","verticalAlignment":"TOP"}} for cell in row]} for row in rows]}},
            {"addNamedRange":{"namedRange":{"name":block_name,"range":area}}},
            {"autoResizeDimensions":{"dimensions":{"sheetId":sheet_id,"dimension":"ROWS",
                                 "startIndex":next_row,"endIndex":next_row+len(rows)}}}
        ])
    endpoint=f"https://sheets.googleapis.com/v4/spreadsheets/{book}"
    return {"needsWrite":bool(requests),"writeUrl":endpoint+":batchUpdate","body":{"requests":requests},
            "readUrl":endpoint+"/values:batchGet?valueRenderOption=UNFORMATTED_VALUE&"+
                      "&".join("ranges="+quote(r,safe="") for r in read_ranges)}


def verify_apps(book, apps, readback, groups=None):
    if readback.get("spreadsheetId")!=book:
        raise ValueError("Google returned the wrong workbook.")
    expected={}
    for app in apps:
        expected[(app["name"],True)]=[HEADERS]
        if groups is not None:
            expected[(app["name"],False)]=groups[app["key"]]
    for block in readback.get("valueRanges",[]):
        name,_,coords=block.get("range","").rpartition("!")
        bounds=re.fullmatch(r"A(\d+):H(\d+)",coords)
        if not bounds:
            raise ValueError("Unexpected Google Sheets column range.")
        rows=expected.pop((name.strip("'"),coords=="A1:H1"),None)
        actual=block.get("values",[])
        if rows is None or int(bounds[2])-int(bounds[1])+1!=len(rows) or sorted(rows)!=sorted(actual):
            raise ValueError(f"Missing, changed, duplicate or misplaced scripts in {name}.")
    if expected:
        raise ValueError("Google Sheets did not return every app's rows.")


def verify(book, day, expected, readback):
    if readback.get("spreadsheetId") != book:
        raise ValueError("Google returned a different workbook. Video generation is on hold.")
    ranges = readback.get("valueRanges", [])
    if len(ranges) != 1:
        raise ValueError("Google did not return the daily script range.")
    a1 = ranges[0].get("range", "").replace("'", "")
    if a1 != f"{tab_title(day)}!A1:H{len(expected)}":
        raise ValueError("The daily Google Sheets range does not match.")
    actual = ranges[0].get("values", [])
    if len(actual) != len(expected) or actual[0] != HEADERS:
        raise ValueError("The Google Sheet is missing script rows or headers. Video generation is on hold.")
    if any(len(row) != len(HEADERS) for row in actual[1:]):
        raise ValueError("The Google Sheet contains an incomplete script row.")
    # Sorting in Sheets does not change which script each row represents.
    if sorted(actual[1:], key=lambda row: row[0]) != sorted(expected[1:], key=lambda row: row[0]):
        raise ValueError("Google Sheets has missing, duplicate, or changed script content. Video generation is on hold.")
