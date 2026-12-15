"""Generate two Hindi scripts per app from Studio's current guides, without queueing work."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
from collections import Counter

import creative_references
import cta_guidance
import feature_ads
import film_writer
import house_ads
import marketing_skills
import screenwriter
import script_novelty


ROOT = Path(__file__).resolve().parent
COPY_FIELDS = (
    "appKey", "title", "hook", "middle", "cta", "featureProofLine", "visual",
    "castBrief", "creativePremise", "painPoint", "emotion", "researchRecord",
)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def atomic_json(path, value):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as file:
        json.dump(value, file, ensure_ascii=False, indent=2)
        file.write("\n")
    Path(file.name).replace(path)


def load_briefs(cfg, research, exclude_day=None):
    briefs = {}
    histories = {}
    packets = []
    db_path = ROOT / "deliveries" / "queue.sqlite"
    db = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    try:
        for app in cfg["apps"]:
            key = app["key"]
            guide = feature_ads.brief(cfg["referenceEdition"], key)
            briefs[key] = guide
            history = feature_ads.recent(db, key, exclude_day=exclude_day)
            histories[key] = history
            angles = research["byApp"][key]["scriptAngles"]
            packets.append({
                "appKey": key, "name": app["name"], "product": app["product"],
                "currentCtaGuidance": cta_guidance.for_app(key, ["Hindi"]),
                "facts": app["brandFacts"], "supportedFeature": guide["feature"],
                "limits": guide["limits"], "demonstration": guide["demonstration"],
                "guideDecision": guide["writingDecision"], "firstAction": guide["targetAction"],
                "competitorFinding": guide["analysis"]["competitorObservation"],
                "competitorRecords": guide["metaResearch"]["records"],
                "observedMechanics": angles[:3],
                "houseAdReferencesInScriptOrder": house_ads.references(key, 1, 2),
                "timing": house_ads.timing_brief("Hindi", cfg["secondsPerScene"]),
                "avoidExistingPremises": [entry["premise"][:155] for entry in history if entry["premise"]],
            })
    finally:
        db.close()
    return briefs, histories, packets


class CodexUsageLimit(RuntimeError):
    """The signed-in service explicitly refused the request before a response."""


def run_codex(instructions, payload, schema, temp, frame_paths=(), *, web_search=False):
    executable = shutil.which("codex")
    if not executable:
        raise RuntimeError("The configured API could not write scripts and Codex CLI is unavailable.")
    schema_file = temp / "review-schema.json"
    response_file = temp / "review-response.json"
    atomic_json(schema_file, schema)
    prompt = instructions + "\n\n" + json.dumps(payload, ensure_ascii=False)
    result = subprocess.run(
        [executable, *(["--search"] if web_search else []), "exec", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check",
         "--sandbox", "read-only", "--output-schema", str(schema_file),
         *(["--image", *map(str, frame_paths)] if frame_paths else []),
         "--output-last-message", str(response_file), "-"],
        cwd=temp, input=prompt.encode("utf-8"), stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE, timeout=480, check=False,
    )
    if result.returncode or not response_file.is_file():
        errors = result.stderr.decode("utf-8", errors="replace")
        if "you've hit your usage limit" in errors.casefold().replace("’", "'"):
            raise CodexUsageLimit("The signed-in Codex account reached its usage limit.")
        summary = [s[:400] for s in errors.splitlines() if re.search(r"error|failed", s, re.I)]
        raise RuntimeError("Codex text writer failed: " + " ".join(summary[-2:]))
    return read_json(response_file)


def write_batch(studio, cfg, packets, temp, history, feedback=None):
    instructions = screenwriter.instructions() + (
        " Create two Hindi production scripts per supplied app with its two assigned films in order. "
        "Use the named app's product facts and currentCtaGuidance. Apply each slot's timing budget. "
        "Write the hook, middle and CTA the way the lead would speak to a friend in everyday Hindi. "
        "Write title, hook, middle, CTA, featureProofLine and speaker in Devanagari. "
        "featureProofLine is an exact quote from the middle. State each scene's location and time, "
        "its cast and one observable action. Copy the assigned filename verbatim to researchRecord. "
        "Use the reference films for craft. Invent a different story, spoken hook and opening action "
        "for each slot across apps and languages. Describe creativePremise, hookMeaning and openingAction "
        "in plain English so the studio can compare their meaning with earlier ads.")
    fields = {name:{"type":"string"} for name in (*COPY_FIELDS, *script_novelty.EXTRA_FIELDS, "sceneHeading", "speaker")}
    fields["creativeTest"] = screenwriter.TEST_SCHEMA
    schema = studio.obj({"scripts":{"type":"array","items":studio.obj(fields)}})
    refs = [r for app in packets for r in app["filmsInScriptOrder"]]
    labels, paths = house_ads.writer_frames(refs)
    payload = {"apps":[{**p,"pastCreatives":script_novelty.writer_brief(history,p["appKey"])} for p in packets],
               "houseVideoFrameOrder":labels}
    if feedback:
        payload["rewriteFeedback"] = feedback
    scripts, engine = studio.review_writer({**cfg,"videosPerDay":0,"allowReviewWriterFallback":True},
        "script-only-review", 1, len(refs), instructions, payload, schema, paths)
    return {"scripts":scripts}, {"engine":engine}


def validate(studio, cfg, briefs, histories, raw, house_references=None, *, cta_version=cta_guidance.VERSION,
             creative_briefs=None):
    names = {app["key"]: app["name"] for app in cfg["apps"]}
    if Counter(item["appKey"] for item in raw["scripts"]) != Counter(dict.fromkeys(names, 2)):
        raise ValueError("The writer must return exactly two scripts for each app.")
    result = []
    ref_indices = Counter()
    for draft in raw["scripts"]:
        script = {field: draft[field].strip() for field in COPY_FIELDS}
        script.update({field:draft[field].strip() for field in script_novelty.EXTRA_FIELDS if field in draft})
        key = script["appKey"]
        required_ctas = {}
        if cta_version == cta_guidance.VERSION:
            cta_guidance.check(key,"Hindi",script["cta"])
        elif cta_version == "2026-12-05-install-and-payoff":
            if creative_briefs is not None:
                required_ctas = cta_guidance.owner_ctas(key,["Hindi"])
            cta_guidance.check(key,"Hindi",script["cta"],required_by_language=required_ctas)
        guide = briefs[key]
        if guide.get("edition") == film_writer.EDITION:
            scene = {"spoken":" ".join(script[k] for k in ("hook","middle","cta")), "visual":script.pop("visual"),
                     "speaker":draft["speaker"],"sceneHeading":draft["sceneHeading"]}
            example = house_references[key][ref_indices[key]]
            ref_indices[key] += 1
            if script.pop("researchRecord") != example["file"]:
                raise ValueError("Use the assigned source film for "+key)
            script.update(appName=names[key],language="Hindi",scenes=[scene],continuity=script["castBrief"],
                          houseReference=example,writerReferenceEdition=film_writer.EDITION,
                          writerLibraryDigest=guide["guideDigest"], mainFeature=script["featureProofLine"],
                          ctaGuidanceVersion=cta_version,sourceUrls=[example["referenceApp"]+"/"+example["file"], *guide["urls"]])
            script["story"] = studio.story_middle(script)
            if cta_version == cta_guidance.VERSION:
                screenwriter.check_brand_integration(key, "Hindi", script["story"])
            creative_references.check_language(script["title"], "Hindi")
            creative_references.check_language(scene["spoken"], "Hindi")
            creative_references.check_app_brand(key,"Hindi",script)
            screenwriter.check_scene(scene,"Hindi")
            house_ads.check_timing(script,"Hindi",cfg["secondsPerScene"])
            if creative_briefs is not None:
                screenwriter.attach_test(script,draft.get("creativeTest"),creative_briefs[key],fixed_cta=bool(required_ctas))
            result.append(script)
            continue
        record = next((r for r in guide["metaResearch"]["records"] if r["record"] == script["researchRecord"]), None)
        if not record:
            raise ValueError(f"Choose a documented competitor record for {key}.")
        spoken = " ".join(script[field] for field in ("hook", "middle", "cta"))
        creative_references.check_language(script["title"], "Hindi")
        creative_references.check_language(spoken, "Hindi")
        scene = {"spoken": spoken, "visual": script.pop("visual")}
        scene.update({key: draft[key] for key in ("sceneHeading", "speaker") if key in draft})
        screenwriter.check_scene(scene, "Hindi")
        script.update(appName=names[key], language="Hindi",
                      scenes=[scene],
                      continuity=script["castBrief"], researchHeadline=record["headline"],
                      sourceUrls=list(dict.fromkeys(
                          [guide["analysis"]["pageLinks"][0], *record["sourceUrls"], guide["evidence"]])))
        script["story"] = studio.story_middle(script)
        if house_references is not None:
            creative_references.check_app_brand(key, "Hindi", script)
            house_ads.check_timing(script, "Hindi", cfg["secondsPerScene"])
            script["houseReference"] = house_references[key][ref_indices[key]]
            ref_indices[key] += 1
        if script["story"] != script["middle"]:
            raise ValueError(f"Separate each story beat cleanly for {key}.")
        feature_ads.validate(script, guide, histories[key], cta_version=cta_version)
        result.append(script)
    return result


def apply_edits(raw, path):
    if not path.exists():
        return raw
    edits = read_json(path)
    drafts = raw["scripts"]
    if len(edits) != len(drafts):
        raise ValueError("The editorial pass must contain one entry per draft, in writer order.")
    revised = []
    for draft, changes in zip(drafts, edits):
        if not isinstance(changes, dict) or set(changes) - set((*COPY_FIELDS, *script_novelty.EXTRA_FIELDS, "sceneHeading", "speaker", "creativeTest")):
            raise ValueError("Only fields from the writing brief can be edited.")
        if changes.get("appKey", draft["appKey"]) != draft["appKey"]:
            raise ValueError("An edit belongs to a different app.")
        revised.append({**draft, **changes})
    return {"scripts": revised}


def review_history(db, batch):
    prefix = f"review:{batch}:"
    return [item for item in script_novelty.history(db) if not item["id"].startswith(prefix)]


def register_review(db, batch, scripts, judge, *, revision=False):
    """Share accepted review scripts with the production writer without queuing clips."""
    db.execute("CREATE TABLE IF NOT EXISTS review_script_catalog(id TEXT PRIMARY KEY, body TEXT NOT NULL)")
    records = [(f"review:{batch}:{i:03d}", json.dumps(s, ensure_ascii=False, sort_keys=True))
               for i,s in enumerate(scripts,1)]
    def prior():
        prefix = f"review:{batch}:"
        return list(map(tuple,db.execute(
            "SELECT id,body FROM review_script_catalog WHERE substr(id,1,?)=? ORDER BY id", (len(prefix),prefix))))
    before = prior()
    if records == before:
        return
    if before and not revision:
        raise ValueError("This review batch already reserved different scripts. Reopen its saved response.")
    history = review_history(db,batch)
    while True:
        script_novelty.check_batch(scripts,history)
        script_novelty.semantic_review(scripts,history,judge)
        with db:
            db.execute("BEGIN IMMEDIATE")
            saved = prior()
            if saved == records:
                return
            if saved != before:
                raise ValueError("Another process revised this review batch. Reopen the saved response.")
            current = review_history(db,batch)
            if current == history:
                db.executemany("INSERT INTO review_script_catalog(id,body) VALUES(?,?) "
                               "ON CONFLICT(id) DO UPDATE SET body=excluded.body", records)
                return
        history = current


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", required=True)
    parser.add_argument("--research-day", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", args.batch):
        parser.error("Use a batch name containing letters, numbers, hyphens or underscores.")
    day = dt.date.fromisoformat(args.research_day).isoformat()
    out = ROOT / "deliveries" / args.batch
    out.mkdir(parents=True, exist_ok=True)
    raw_file = out / "writer-response.json"
    pending_file = out / "writer-response.pending.json"
    cfg = read_json(ROOT / "brief.json")
    existing = read_json(raw_file) if raw_file.is_file() else None
    fresh = existing is None or existing.get("writerReferenceEdition") == film_writer.EDITION
    if fresh:
        briefs, histories, packets = {}, {}, []
        research_file = ROOT/"deliveries"/day/"research.json"
        reports = read_json(research_file).get("byApp",{}) if research_file.is_file() else {}
        for app in cfg["apps"]:
            name = app["key"]
            refs, digest = film_writer.references(name,1,2)
            briefs[name] = {"edition":film_writer.EDITION, "guideDigest":digest, "urls":app["sources"]}
            packets.append({"appKey":name, "name":app["name"], "productFacts":app["brandFacts"],
                            "product":app["product"], "currentCtaGuidance":cta_guidance.for_app(name,["Hindi"]),
                            "competitorAdAnalysis":screenwriter.research_brief(reports.get(name,{})),
                            "timing":house_ads.timing_brief("Hindi",cfg["secondsPerScene"]), "filmsInScriptOrder":refs})
        guide_hashes = {key:value["guideDigest"] for key,value in briefs.items()}
    else:
        research = read_json(ROOT / "deliveries" / day / "research.json")
        briefs, histories, packets = load_briefs(cfg, research, exclude_day=args.batch)
        guide_hashes = {key: {"feature": guide["pdfSha256"], "meta": guide["metaResearch"]["sha256"]}
                        for key, guide in briefs.items()}
    with tempfile.TemporaryDirectory(prefix="studio-script-review-", ignore_cleanup_errors=True) as work:
        temp = Path(work)
        os.environ["STUDIO_OUTPUT"] = str(temp)
        import studio
        catalog = sqlite3.connect(ROOT / "deliveries" / "queue.sqlite", timeout=30)
        catalog.row_factory = sqlite3.Row
        try:
            if existing and (existing["researchDay"] != day or existing["guideHashes"] != guide_hashes
                    or (not fresh and existing["marketingSkills"] != marketing_skills.REVISION)):
                raise ValueError("This batch used a different research brief. Choose a new batch name.")
            feedback = None
            edits = out / "editorial-revisions.json"
            cfg_review = {**cfg, "videosPerDay":0, "allowReviewWriterFallback":True}
            for attempt in range(3):
                receipt = existing
                if receipt is None and pending_file.is_file() and not feedback:
                    receipt = read_json(pending_file)
                    if (receipt.get("researchDay") != day or receipt.get("guideHashes") != guide_hashes
                            or receipt.get("scriptNovelty") != script_novelty.VERSION):
                        raise ValueError("This pending review used a different brief. Choose a new batch name.")
                    if receipt.get("contentWriterVersion") != screenwriter.VERSION:
                        receipt = None
                if receipt is None:
                    raw, engine = write_batch(studio, cfg, packets, temp, review_history(catalog,args.batch), feedback)
                    receipt = {"writer":engine, "researchDay":day, "writerReferenceEdition":film_writer.EDITION,
                               "ctaGuidanceVersion":cta_guidance.VERSION, "scriptNovelty":script_novelty.VERSION,
                               "contentWriterVersion":screenwriter.VERSION,
                               "creativeBriefs":{p["appKey"]:p["competitorAdAnalysis"] for p in packets},
                               "createdUtc":dt.datetime.now(dt.timezone.utc).isoformat(),
                               "houseReferences":{p["appKey"]:p["filmsInScriptOrder"] for p in packets},
                               "guideHashes":guide_hashes, **raw}
                    atomic_json(pending_file,receipt)
                edited = apply_edits(receipt, edits)
                try:
                    scripts = validate(studio, cfg, briefs, histories, edited, receipt.get("houseReferences"),
                                       cta_version=receipt.get("ctaGuidanceVersion"),creative_briefs=receipt.get("creativeBriefs"))
                except (screenwriter.InvalidCreativeTest, screenwriter.InvalidStory) as exc:
                    if existing or edits.exists() or attempt == 2:
                        raise
                    feedback = str(exc)
                    continue
                if receipt.get("scriptNovelty"):
                    try:
                        register_review(catalog,args.batch,scripts,lambda payload:
                            studio.novelty_judge(cfg_review,args.batch,1,len(scripts),payload),
                            revision=existing is not None)
                    except script_novelty.DuplicateConcept as exc:
                        if existing or edits.exists() or attempt == 2:
                            raise
                        feedback = str(exc)
                        continue
                break
            if existing is None:
                pending_file.replace(raw_file)
            atomic_json(out / "review-drafts.json", scripts)
            screenwriter.save_review(out / "review.fountain", scripts)
            print(f"Validated {len(scripts)} Hindi scripts from {receipt['writer']['engine']}.")
        finally:
            studio.DB.close()
            catalog.close()


if __name__ == "__main__":
    main()
