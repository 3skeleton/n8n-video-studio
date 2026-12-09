"""Bind each ad to its campaign page and compare its execution with recent ads."""
from difflib import SequenceMatcher
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
import re
import unicodedata
import creative_references

def catalog(edition):
    path=creative_references.ROOT/edition/"campaign-features.json"
    return json.loads(path.read_text("utf-8"))

def pdf_bytes(edition,name):
    published=creative_references.ROOT.parents[1]/"output"/"pdf"/name
    return (published if published.is_file() else creative_references.ROOT/edition/name).read_bytes()

@lru_cache(maxsize=2)
def meta_records(document):
    from pypdf import PdfReader
    records={}
    for page_no,page in enumerate(PdfReader(BytesIO(document)).pages,1):
        text=page.extract_text() or ""
        links=list(dict.fromkeys(url for a in page.get("/Annots",[])
                    if (url:=a.get_object().get("/A",{}).get("/URI","")).startswith("https://")))
        for block in re.split(r"(?m)(?=^C\d{2}\s+/)",text):
            match=re.match(r"^(C\d{2})\s+/\s*(.+)\n",block)
            if not match or "\nGUIDE FOR " not in block:continue
            observed,instruction=block.split("\nGUIDE FOR ",1)
            lines=observed.splitlines()
            ad_id=lines[1].strip()
            sources=[url for url in links if ad_id.isdecimal() and url.endswith(ad_id)]
            if not ad_id.isdecimal() and len(links)==1:
                sources=links
            records[match[1]]={"record":match[1],"page":page_no,"advertiser":match[2].strip("/ "),
                "sourceUrls":sources,
                "headline":lines[2],"observation":" ".join(lines[4:]),"app":instruction.splitlines()[0].strip()}
    return records

@lru_cache(maxsize=2)
def shooting_briefs(document):
    from pypdf import PdfReader
    briefs={}
    for n,page in enumerate(PdfReader(BytesIO(document)).pages,1):
        text=page.extract_text() or ""
        if "SEVEN APP BRIEFS" not in text:continue
        for match in re.finditer(r"(?m)^(Hima|Yappr|BLR Connect|MixMatch|Chat Street|Hi\s?Mitra|Jyotara)\n([^\n]+)\nOpening A ",text):
            ref=re.search(r"(?ms)^Shoot (.*?)\nMeasure (.*?)\nResearch (C\d{2}) [·•] ([^\n]+)",text[match.end():])
            if ref:
                key=re.sub("[^a-z0-9]","",match[1].casefold())
                briefs[key]={"page":n,"exampleTitle":match[2],"exampleDirection":" ".join(ref[1].split()),
                             "measure":" ".join(ref[2].split()),"exampleRecord":ref[3],"creativeDevice":ref[4]}
    return briefs

@lru_cache(maxsize=2)
def campaign_pages(document):
    from pypdf import PdfReader
    pages={}
    for number,page in enumerate(PdfReader(BytesIO(document)).pages,1):
        lines=[s.strip() for s in (page.extract_text() or "").splitlines() if s.strip()]
        if len(lines)<7 or not lines[2].endswith(" campaign"):continue
        app=re.sub(r"[^a-z0-9]","",lines[2].removesuffix(" campaign").casefold())
        if app in pages:raise ValueError(f"Multiple campaign pages found for {app}.")
        def section(start,end):
            i=lines.index(start);j=lines.index(end,i+1)
            return lines[i+1:j]
        goal=section("What counts as success","QUALITY CHECK")
        route=section("What to do in the app","What counts as success")
        competitor=section("WHAT THE COMPETITOR EVIDENCE SUGGESTS","Official Google Play listing")
        urls=[a.get_object().get("/A",{}).get("/URI") for a in page.get("/Annots",[])]
        pages[app]={"page":number,"lead":" ".join(s for s in lines[5:lines.index("WHO THIS IS FOR")] if s!="PROPOSED AD MESSAGE"),
            "audience":" ".join(section("WHO THIS IS FOR","WHAT COMES SECOND")),
            "supportingFacts":" ".join(section("WHAT COMES SECOND","What to promote")),
            "userActions":[route[route.index(str(i))+1] for i in (1,2,3)],
            "implementationNotes":" ".join(route[route.index("3")+2:]),
            "firstUseEvent":goal[0],"successDefinition":" ".join(goal[1:]),
            "competitorObservation":" ".join(competitor),"pageLinks":[u for u in urls if u and u.startswith("https://")],
            "proposed":"PROPOSED AD MESSAGE" in lines[:lines.index("WHO THIS IS FOR")],
            "pageDigest":sha256("\n".join(lines).encode()).hexdigest()}
    return pages

def brief(edition,app):
    guide=catalog(edition)
    if app not in guide["apps"]:return None
    entry=guide["apps"][app];source=guide["source"]
    data=pdf_bytes(edition,source)
    key=re.sub(r"[^a-z0-9]","",app.casefold())
    analysis=campaign_pages(data).get(key)
    if not analysis:raise ValueError("No campaign page in the performance marketing PDF for "+app)
    result={"source":source,**entry,"page":analysis["page"],"pdfSha256":sha256(data).hexdigest(),"analysis":analysis}
    meta=pdf_bytes(edition,guide["productionGuide"])
    records=meta_records(meta)
    examples=[records[k] for k in entry["researchRecords"]]
    if any(re.sub(r"[^a-z0-9]","",e["app"].casefold())!=key for e in examples):raise ValueError("Research record belongs to a different app.")
    result["metaResearch"]={"source":guide["productionGuide"],"sha256":sha256(meta).hexdigest(),"records":examples,
                            "shootingBrief":shooting_briefs(meta)[key]}
    if analysis["proposed"]:
        result["writingDecision"]="Use only the confirmed capability in feature and limits. Treat the proposed message and its KPI as conditional."
        result["targetAction"]=entry["availableFirstAction"]
    else:
        result["writingDecision"]="Lead with the PDF's customer promise, dramatize one of its first-use actions, and close on the action the viewer can take."
        result["targetAction"]=analysis["firstUseEvent"]
    return result

def recent(db,app,exclude_day=None):
    rows=db.execute("SELECT body FROM scripts WHERE json_extract(body,'$.appKey')=? "
                    "AND (? IS NULL OR day<>?) ORDER BY rowid DESC LIMIT 60",(app,exclude_day,exclude_day))
    return [example(json.loads(row[0])) for row in rows]

def example(s):
    return {"hook":s["hook"],"premise":s.get("creativePremise") or s["scenes"][0]["visual"],
            "proof":s.get("featureProofLine",""),"cast":s.get("castBrief","")}

def normalized(text):
    return " ".join("".join(c if c.isalnum() or unicodedata.category(c).startswith("M") else " "
                            for c in unicodedata.normalize("NFC",text).casefold()).split())

def validate(script,campaign,history,*,cta_version=None):
    premise=script["creativePremise"].strip();proof=script["featureProofLine"].strip()
    if len(premise.split())<4 or not proof or not any(proof in scene["spoken"] for scene in script["scenes"]):
        raise ValueError("Give the ad a specific situation and quote the spoken line demonstrating its main feature.")
    new=example(script)
    for old in history:
        for field in ("hook","premise","proof","cast"):
            a,b=normalized(new[field]),normalized(old.get(field,""))
            if a and b and (a==b or (min(len(a),len(b))>=20 and SequenceMatcher(None,a,b,autojunk=False).ratio()>=.84)):
                raise ValueError("This app has a recent ad with the same "+field+". Use a different situation and demonstration.")
    script.update(mainFeature=campaign["feature"],featureGuide=campaign["source"],featureGuidePage=campaign["page"])
    script.update(featureGuidePageDigest=campaign["analysis"]["pageDigest"],featureTargetAction=campaign["targetAction"])
    if cta_version:
        script.update(ctaGuidanceVersion=cta_version, mainFeature=proof, featureTargetAction=script["cta"],
                      historicalGuideFeature=campaign["feature"], historicalGuideAction=campaign["targetAction"])
    refs={r["record"]:r for r in campaign["metaResearch"]["records"]}
    if script.get("researchRecord") not in refs or len(script.get("castBrief","").split())<6:
        raise ValueError("The ad requires an original adult cast brief and a matching Meta research record.")
    script.update(metaGuide=campaign["metaResearch"]["source"],metaGuidePage=refs[script["researchRecord"]]["page"])
    history.append(new)
