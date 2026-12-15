"""Studio screenwriter instructions and lossless dialogue review in Fountain format."""
import hashlib
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit

import creative_references
import cta_guidance


SKILL = Path(__file__).resolve().parent / "skills" / "studio-screenwriter" / "SKILL.md"
VERSION = "connected-story-v7"
HOOK_TYPES = ("question", "story", "curiosity", "problem", "before and after",
              "direct statement", "negative", "statistic", "social proof")
TEST_VARIABLES = ("hook", "benefit framing", "audience framing", "CTA framing")
SIGNALS = ("early retention", "completion rate", "click-through rate", "install rate")
TEST_SCHEMA = {
    "type":"object", "additionalProperties":False, "required":[
        "hookType", "variable", "comparison", "signal", "reason", "evidenceId"],
    "properties":{
        "hookType":{"type":"string", "enum":list(HOOK_TYPES)},
        "variable":{"type":"string", "enum":list(TEST_VARIABLES)},
        "comparison":{"type":"string"},
        "signal":{"type":"string", "enum":list(SIGNALS)},
        "reason":{"type":"string"},
        "evidenceId":{"type":["string","null"]},
    },
}
NARRATOR = {
    "Hindi": "वाचक", "Tamil": "கதைசொல்லி", "Telugu": "కథకుడు",
    "Kannada": "ನಿರೂಪಕ", "Malayalam": "കഥാവാചകൻ", "English": "NARRATOR",
}


def instructions(skill=SKILL):
    source = skill.read_text(encoding="utf-8-sig")
    _, separator, body = source.partition("\n---\n")
    if not source.startswith("---\n") or not separator:
        raise ValueError(f"Invalid Studio skill frontmatter in {skill.name}.")
    guidance = body.partition("\n## Sources")[0].strip()
    if not guidance:
        raise ValueError(f"The Studio skill at {skill} contains no guidance.")
    return guidance


def single_line(text):
    return " ".join(text.split())


class InvalidCreativeTest(ValueError):
    """The writing draft has an unusable or unsupported creative test."""


class InvalidStory(ValueError):
    """The spoken draft is missing a beat of the story."""


def check_studio_visual(scene):
    """The automatic writer cannot plan edits that depend on an absent capture."""
    if re.search(r"\btest[- ]account\b|\b(?:genuine|actual|real|authentic)\s+"
                 r"(?:[\w-]+\s+){0,5}(?:capture|footage|gameplay|screen recording)\b|"
                 r"\b(?:in[- ]app|app|screen|gameplay)\s+(?:insert|cutaway|capture)\b",
                 scene["visual"], re.IGNORECASE):
        raise InvalidStory("No app recording was supplied for this automatic script. Show app use through the lead's physical actions and dialogue in the live-action shot.")


def check_brand_integration(app_key, language, middle):
    if app_key in cta_guidance.BRANDS and not cta_guidance.brand_mention(
        app_key, language, cta_guidance.compact(middle)
    ):
        raise InvalidStory(f"Name the app in the spoken {language} story as the lead uses its feature.")


def research_brief(report):
    """Only give the writer creative angles that the app's research actually cited."""
    sources = set(report.get("sources") or [])
    usable = {}
    for angle in report.get("scriptAngles") or []:
        if not isinstance(angle,dict):
            continue
        url = angle.get("evidenceUrl", "")
        if not isinstance(url,str) or url not in sources:
            continue
        try:
            address = urlsplit(url)
        except ValueError:
            continue
        if address.scheme != "https" or not address.hostname or address.username or address.password:
            continue
        raw_idea, raw_tactic = angle.get("idea"), angle.get("observedTactic")
        if not all(isinstance(v,str) and v.strip() for v in (raw_idea,raw_tactic)):
            continue
        idea, tactic = single_line(raw_idea), single_line(raw_tactic)
        identity = hashlib.sha256("\n".join((url,idea,tactic)).encode()).hexdigest()[:16]
        usable[identity] = {**angle,"id":identity,"idea":idea,"observedTactic":tactic}
        if len(usable)==8:
            break
    return {"samplePatterns":report.get("sampleCounts",{}), "creativeTests":list(usable.values()),
            "coverageNotes":(report.get("coverageNotes") or [])[:10]}


def attach_test(script, creative_test, brief, *, fixed_cta=False):
    """Validate the experiment and bind any evidence to the supplied research."""
    if not isinstance(creative_test,dict) or set(creative_test)!=set(TEST_SCHEMA["required"]):
        raise InvalidCreativeTest("Include a hook type, one test variable, a comparison, a signal and a reason.")
    for field,allowed in (("hookType",HOOK_TYPES),("variable",TEST_VARIABLES),("signal",SIGNALS)):
        if creative_test[field] not in allowed:
            raise InvalidCreativeTest(f"Choose one supported value for {field}.")
    if fixed_cta and creative_test["variable"]=="CTA framing":
        raise InvalidCreativeTest("The spoken CTA is fixed. Test the hook, benefit or audience framing.")
    result = dict(creative_test)
    for field in ("comparison","reason"):
        value = result[field]
        if not isinstance(value,str) or not 3<=len(value.split())<=40:
            raise InvalidCreativeTest(f"Give the test a specific {field} in 3–40 words.")
        if "https://" in value.casefold() or "http://" in value.casefold() or creative_references.DESIGN_COPY.search(value):
            raise InvalidCreativeTest("Keep links and visual production instructions out of the test explanation.")
        result[field] = single_line(value)
    evidence_id = result["evidenceId"]
    if evidence_id is not None:
        selected = next((a for a in brief["creativeTests"] if a["id"]==evidence_id),None)
        if not selected:
            raise InvalidCreativeTest("Cite an evidence ID from the app's supplied creative tests, or use null.")
        result["evidenceUrl"] = selected["evidenceUrl"]
        script["sourceUrls"] = list(dict.fromkeys([*script["sourceUrls"],selected["evidenceUrl"]]))
    script.update(contentWriterVersion=VERSION,creativeTest=result)


def test_note(script):
    test = script.get("creativeTest")
    if not test:
        return ""
    return (f"Creative test — {test['hookType'].capitalize()} hook. Test {test['variable']}.\n"
            f"Compare — {test['comparison']}\n"
            f"Measure — {test['signal']}.\n"
            f"Hypothesis — {test['reason']}")


def check_scene(scene, language):
    if "speaker" in scene or "sceneHeading" in scene:
        if not scene.get("sceneHeading", "").strip():
            raise ValueError("Give the scene a location and time for the screenplay.")
        creative_references.check_language(scene.get("speaker", ""), language)


def save_review(path, scripts):
    blocks = ["Title: Studio script review"]
    previous_app = None
    for ad_number, script in enumerate(scripts, 1):
        app = single_line(script.get("appName") or "Studio")
        title = single_line(script["title"])
        if app != previous_app:
            blocks.append(f"# {app}")
            previous_app = app
        blocks.append(f"## {title}")
        if note := test_note(script):
            blocks.append("[[" + single_line(note).replace("[","").replace("]","") + "]]")
        for scene_number, scene in enumerate(script["scenes"], 1):
            setting = single_line(scene.get("sceneHeading", "")).lstrip(".")
            heading = f".AD {ad_number} / {app} / {title} / SCENE {scene_number}"
            if setting:
                heading += f" — {setting}"
            speaker = single_line(scene.get("speaker", "")).lstrip("@")
            speaker = speaker or NARRATOR.get(script.get("language"), "NARRATOR")
            visual = single_line(scene["visual"])
            dialogue = single_line(scene["spoken"])
            blocks.extend([heading, "!" + visual, f"@{speaker}\n{dialogue}"])
    # Replace the whole file after formatting so a partial batch never appears as a complete review.
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False,
                                     encoding="utf-8", newline="\n") as output:
        output.write("\n\n".join(blocks) + "\n")
    Path(output.name).replace(path)
