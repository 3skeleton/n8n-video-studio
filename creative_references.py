"""Resolve the app-specific edition used by the n8n studio worker."""
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
import house_ads

ROOT = Path(__file__).resolve().parent / "references"
FIRST_EDITION = "2026-12-04"


@lru_cache(maxsize=8)
def catalog(edition):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", edition):
        raise ValueError("Invalid creative reference edition.")
    data = json.loads((ROOT / edition / "catalog.json").read_text(encoding="utf-8"))
    if data["edition"] != edition:
        raise ValueError("Creative reference edition does not match its directory.")
    return data


def profile(cfg, key, edition=None):
    if not key:
        return None
    data = catalog(edition or cfg.get("referenceEdition", FIRST_EDITION))
    app = data["apps"].get(key)
    if not app:
        return None
    return {"edition":data["edition"], "house":data["house"], **app}


LANGUAGES = {"tamil":("ta","TAMIL"), "kannada":("kn","KANNADA"), "english":("en","LATIN"),
             "telugu":("te","TELUGU"), "hindi":("hi","DEVANAGARI"), "malayalam":("ml","MALAYALAM")}
DESIGN_COPY = re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgb|hsl)a?\s*\(|\b(?:hex code|colour code|color code|brand guidelines?|accent palette|wordmark)\b",re.I)

def caption_font(language):
    script = LANGUAGES[language.strip().casefold()][1]
    # The original Tamil font also carries the Latin glyphs used in older English ads.
    family = "Tamil" if script == "LATIN" else script.title()
    return ROOT.parent / "fonts" / f"NotoSans{family}.ttf"

def check_language(text, language):
    spec=LANGUAGES.get(language.strip().casefold())
    if not spec or not text.strip() or DESIGN_COPY.search(text):
        raise ValueError("Choose a supported language and use plain audience-facing copy.")
    scripts={unicodedata.name(c,"").split(" ")[0] for c in text if c.isalpha()}
    if scripts!={spec[1]}:
        raise ValueError(f"Write every spoken word, caption and CTA in {language}, using its own script.")

def check_app_brand(app, language, script):
    if app != "himitra" or language.strip().casefold() != "hindi":
        return
    spoken = " ".join(" ".join(scene["spoken"].split()) for scene in script["scenes"])
    audience_copy = " ".join([spoken, *(script.get(field, "") for field in ("title", "hook", "cta"))])
    if "हाई मित्रा" not in spoken or "हाईमा" in audience_copy:
        raise ValueError("For HiMitra in Hindi, speak हाई मित्रा. हाईमा is the separate Hima app.")


def clip_direction(ref=None, final_scene=False):
    return ("Live-action observational performance, ordinary adult and lived-in setting, light motivated by the location and time of day, "
            "natural skin texture, slight handheld movement. One believable action per beat. Eyes and hands "
            "follow the action. Keep screens, signs and writing outside the frame. Clean footage only. "
            "No graphical overlays, interface, invented lettering, floating panels, branding or subtitles.")

def clip_prompt(script, scene, language, *, seconds=15, final_scene=None, engineered_direction=None):
    check_language(scene["spoken"],language)
    staging=" ".join([script.get("castBrief",""),script.get("continuity",""),scene["visual"]]).strip()
    if DESIGN_COPY.search(staging):
        raise ValueError("Art direction contains design specifications in a generated shot.")
    if script.get("appKey") == "hima" and language.strip().casefold() == "english" and re.search(r"\bHima\b", scene["spoken"], re.I):
        staging += ' Pronounce the app name Hima as "HIGH-maa".'
    if final_scene is None:
        final_scene = bool(script.get("scenes") and script["scenes"][-1] == scene)
    timing = house_ads.final_direction(script["cta"], language, seconds) if final_scene and script.get("cta") else ""
    direction = engineered_direction if engineered_direction is not None else house_ads.shot_guidance(script)
    return ("\n".join(filter(None, [clip_direction(), staging, direction, timing])) +
            " Film the live-action portion. Actual app captures and brand cards belong in the edit when supplied. "
            "Keep each person's assigned role, face and voice consistent throughout the shot. "
            "Only the following dialogue is spoken. Deliver it once, in conversational " + language +
            ", including the entire last sentence.\n" + scene["spoken"])


def end_card(ref, language, cta):
    base = ROOT / ref["edition"]
    if language.strip().casefold()=="english":
        return {"asset":base/ref["endCard"]}
    return {"asset":base/ref["icon"], "name":ref["displayName"], "action":cta, "language":language,
            "colors":ref["brand"]["endCardColors"]}
