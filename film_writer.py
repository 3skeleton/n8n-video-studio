"""First-party dialogue and staging used by the Studio writing node."""
import hashlib
import json
from pathlib import Path
from manual_test import RETIRED_APP_KEYS


EDITION = "2026-12-07-source-films"
LIBRARY = Path(__file__).resolve().parent / "references" / EDITION / "films.json"


def read_library():
    data = LIBRARY.read_bytes()
    films = json.loads(data)
    if not films or len({f["sha256"] for f in films}) != len(films):
        raise ValueError("The writing library needs a distinct record for each source film.")
    return films, hashlib.sha256(data).hexdigest()


def copies(app=None):
    """The complete review copy keeps source-only offers, endings and uncertainty visible."""
    films, digest = read_library()
    selected = [f for f in films if app is None or f["app"] == app]
    return {"edition": EDITION, "guideDigest": digest, "scripts": selected}


def references(app, start, count):
    films, digest = read_library()
    films = [film for film in films if film["app"] not in RETIRED_APP_KEYS]
    matched = [f for f in films if f["app"] == app and f["productionUse"] == "adapt"]
    supporting = [f for f in films if f["app"] == app and f.get("transferTechnique")]
    pool = matched or [f for f in films if f["productionUse"] == "adapt"]
    if not pool:
        raise ValueError("No writing reference is available.")
    refs = []
    for i in range(start, start + count):
        f = pool[(i - 1) % len(pool)]
        ref = {"edition": EDITION, "file": f["file"], "sha256": f["sha256"],
               "scope": "app" if matched else "portfolio", "referenceApp": f["app"],
               "writingCue": f["technique"], "generation": [],
               "sourceBeatOrder": [beat["role"] for beat in f["beatMap"]["spokenBeats"]],
               "sourceCtaPlacement": f["beatMap"]["ctaPlacement"]}
        if matched:
            ref.update(appKey=app, sourceLanguage=f["language"], sourceSeconds=f["seconds"],
                       originalDialogue=f["source"], hindiDialogue=f["hindi"], sourceNote=f["note"],
                       sourceObservations=[f["visual"]], direction=f["visual"], beatMap=f["beatMap"])
            if supporting:
                other = supporting[(i - 1) % len(supporting)]
                ref["secondaryTechnique"] = {"file":other["file"], "technique":other["transferTechnique"]}
        refs.append(ref)
    return refs, digest
