"""Carry the same first-party creative reference from script review into the shot prompt."""
import base64
import json
import math
from pathlib import Path
import re
import film_writer


ROOT = Path(__file__).resolve().parent / "references" / "house-ads"
DIRECT = {"hima", "yappr", "mixmatch"}
RELEASE_SECONDS = 0.75
# Planning estimates. A real recording and its complete ending still have to pass the editor.
WORDS_PER_SECOND = {"hindi": 2.15, "english": 2.25, "tamil": 1.8, "telugu": 1.9,
                    "kannada": 1.85, "malayalam": 1.75}
EMPTY_INVITATIONS = {"आज ही", "अभी", "अभी करो", "आज ही करें", "इसे आज़माएँ", "अभी आज़माएं",
                     "இப்போதே", "இன்றே", "ఇప్పుడే", "ఈరోజే", "ಈಗಲೇ", "ಇಂದೇ",
                     "ഇപ്പോൾ തന്നെ", "ഇന്നുതന്നെ", "today", "do it now", "try it now"}


def references(app, start, count):
    """Assign techniques by slot, so scripts in a batch have different starting points."""
    shared = json.loads((ROOT / "shared.json").read_text("utf-8"))
    if app not in DIRECT:
        return [{"scope": "portfolio", "writing": shared["writing"], "generation": shared["generation"]}
                for _ in range(count)]
    data = json.loads((ROOT / (app + ".json")).read_text("utf-8"))
    if data["appKey"] != app or not data["clips"]:
        raise ValueError("The house video reference does not match the app.")
    primary = [clip for clip in data["clips"] if clip.get("use") != "style-only"]
    style = [clip for clip in data["clips"] if clip.get("use") == "style-only"]
    if not primary:
        raise ValueError("Choose an example that fits the current app campaign.")
    result = []
    for slot in range(start, start + count):
        clip = primary[(slot - 1) % len(primary)]
        ref = {"scope": "app", "appKey": app, "file": clip["file"], "sha256": clip["sha256"],
               "sourceLanguage": clip["language"], "sourceSeconds": clip["seconds"],
               "sourceObservations": clip["observations"], "writingCue": clip["writingCue"],
               "direction": clip["direction"], "writing": data["writing"], "generation": data["generation"]}
        if style:
            example = style[(slot - 1) % len(style)]
            ref["optionalStaging"] = {key: example[key] for key in ("file", "sha256", "direction")}
        result.append(ref)
    return result


def writer_frames(refs):
    """Primary campaign examples only. Frame order matches the labels sent with the prompt."""
    unique = {r["sha256"]: r for r in refs if r["scope"] == "app"}
    labels = []
    paths = []
    for checksum, ref in unique.items():
        if not re.fullmatch("[a-f0-9]{64}", checksum):
            raise ValueError("Invalid reference video checksum.")
        folder = film_writer.LIBRARY.parent if ref.get("edition") == film_writer.EDITION else ROOT
        paths.append(folder / "frames" / (checksum + ".jpg"))
        labels.append({"app": ref["appKey"], "file": ref["file"]})
    return labels, paths


def input_images(paths):
    return ["data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode("ascii") for path in paths]


def shot_guidance(script):
    ref = script.get("houseReference")
    if ref is None:
        # Old approvals have no chosen film. Use the app's general direction only.
        key = script.get("appKey")
        file = key + ".json" if key in DIRECT else "shared.json"
        ref = json.loads((ROOT / file).read_text("utf-8"))
    if ref.get("scope") == "app" and ref.get("appKey") != script.get("appKey"):
        raise ValueError("The approved writing and shot references belong to different apps.")
    directions = [*ref["generation"], ref.get("direction", "")]
    if ref.get("optionalStaging"):
        directions.append("Where it suits the approved scene, use this performance detail: " +
                          ref["optionalStaging"]["direction"])
    return " ".join(directions).strip()


def timing_brief(language, seconds):
    rate = WORDS_PER_SECOND[language.strip().casefold()]
    # Leave an opening breath, a beat before the CTA and room after the final consonant.
    budget = math.floor((seconds - RELEASE_SECONDS - 0.65) * rate)
    # A close can need both an install instruction and the reason to act. Let it
    # use up to half the take, within the same total spoken-word budget.
    return {"sceneSeconds": seconds, "maxSpokenWordsPerScene": budget,
            "maxCtaWords": max(2, min(budget, math.floor(seconds * .5 * rate))),
            "quietSecondsAfterCta": RELEASE_SECONDS}


def check_timing(script, language, seconds):
    budget = timing_brief(language, seconds)
    scenes = script["scenes"]
    cta = script.get("cta", "").split()
    if not scenes or not cta or scenes[-1]["spoken"].split()[-len(cta):] != cta:
        raise ValueError("Put the complete approved CTA at the end of the final scene.")
    invitation = " ".join(cta).strip(".,!?।॥… ").casefold()
    if invitation in EMPTY_INVITATIONS:
        raise ValueError("The CTA needs to name the action the viewer can take in this app.")
    if len(cta) > budget["maxCtaWords"]:
        raise ValueError(f"Fit the app invitation and concrete benefit in {budget['maxCtaWords']} spoken words. Keep the complete ending.")
    for scene in scenes:
        if len(scene["spoken"].split()) > budget["maxSpokenWordsPerScene"]:
            raise ValueError(f"Shorten the hook or story to preserve the full CTA in a natural {seconds}-second take "
                             f"(up to {budget['maxSpokenWordsPerScene']} {language} words per scene).")


def final_direction(cta, language, seconds):
    rate = WORDS_PER_SECOND[language.strip().casefold()]
    start_by = max(0, seconds - RELEASE_SECONDS - max(2.6, len(cta.split()) / rate + 0.55))
    return (f"In this {seconds}-second take begin the last invitation by {start_by:.1f}s. "
            f"Give the final word its full sound and keep the shot quiet for at least {RELEASE_SECONDS}s afterward. "
            "Carry the preceding thought into the invitation on a natural breath. Keep the speaker's voice clear above the room tone.")
