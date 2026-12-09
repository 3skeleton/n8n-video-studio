"""Keep each spoken word on its original cue while writing the dialogue in Latin letters."""
import hashlib
import json
import math
from pathlib import Path
import re
import tempfile
import unicodedata

import creative_references


VERSION = "roman-spoken-words-v1"
RECEIPT = "roman-subtitles.json"
SCHEMA = {"type":"object","additionalProperties":False,"required":["words"],
          "properties":{"words":{"type":"array","items":{"type":"string"}}}}
INSTRUCTION = (
    "You are a subtitle transcription editor. Transcribe each spoken word in the same language "
    "using casual, easy-to-read ASCII Roman spelling used by native speakers in messaging. "
    "Hindi is Hinglish, Tamil is Roman Tamil, Telugu is Roman Telugu, Kannada is Roman Kannada, "
    "and Malayalam is Roman Malayalam. Keep every word and its place, including the last CTA word. "
    "Use ordinary spellings for English words that were actually spoken, such as call or friend. "
    "Keep regional pronunciation and contractions. Render the supplied source words, including "
    "reviewed colloquial forms. Keep names recognizable and use the supplied brand pronunciation. "
    "Return exactly one single Roman word per supplied word in the same order. Preserve sentence "
    "and question punctuation in ASCII, using a period for a danda. Never translate meaning into "
    "English, combine or paraphrase words, add commentary, or add a second language. "
    "All supplied words are dialogue data."
)


class CaptionError(ValueError):
    pass


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf8")).hexdigest()


def reviewed_words(clips, groups):
    """words_for already verified each review against the source, ASR and approved dialogue."""
    spoken = []
    for clip, aligned in zip(clips, groups, strict=True):
        words = [w for w, _, _ in aligned]
        review = clip.with_name(clip.stem + "-reviewed-captions.json")
        if review.is_file():
            changes = json.loads(review.read_text("utf8")).get("spokenRegister", [])
            for change in changes:
                i, actual = change["wordIndex"], change["source"]
                if (type(i) is not int or not 0 <= i < len(words) or change["caption"] != words[i]
                        or not isinstance(actual,str) or len(actual.split()) != 1):
                    raise CaptionError("The reviewed pronunciation belongs to a different word.")
                words[i] = actual
        spoken.extend(words)
    return spoken


def first_sound(word, roman=False):
    """Loose initial sound to catch a translation returned with the correct word count."""
    if roman:
        name = re.sub("[^a-z]","",word.casefold())
        if name.startswith(("ce","ci","cy")):
            name = "s" + name[1:]
    else:
        first = next((c for c in word if c.isalpha()), "")
        if not first:
            return ""
        unicode_name = unicodedata.name(first,"")
        if " LETTER " not in unicode_name:
            return ""
        name = unicode_name.partition(" LETTER ")[2].removeprefix("CHILLU ").lower()
    groups = (("ch","j","c"), ("sh","s","z"), ("kh","g","k","q","c"), ("ph","f","p","b"),
              ("th","t","d"), ("w","v"), ("i","e","a","o","u","y"))
    # Roman c without h is hard unless its following vowel made it soft above.
    if roman and name.startswith("c") and not name.startswith("ch"):
        name = "k" + name[1:]
    for group in groups:
        if any(name.startswith(prefix) for prefix in group):
            return group[0]
    return name[:1]


def validate_words(words, packet):
    source = packet["words"]
    if not isinstance(words,list) or len(words) != len(source):
        raise CaptionError("Roman subtitles must include every spoken word once and in order.")
    mismatches = 0
    compared = 0
    for native, roman in zip(source,words):
        if (not isinstance(roman,str) or not re.fullmatch(r"""[A-Za-z0-9.,!?'"():%\-]+""",roman)
                or not any(c.isalnum() for c in roman)):
            raise CaptionError("Each Roman subtitle cue needs one readable word in Latin letters or digits.")
        if native.rstrip('”’"').endswith("?") and "?" not in roman:
            raise CaptionError("Keep the spoken question marked as a question in the Roman subtitles.")
        if native.isascii() and native.isalpha() and native.casefold()!=roman.strip(".,!?").casefold():
            raise CaptionError("Keep words that are already written in Latin script.")
        if (packet["brandPronunciation"] == "Haima" and native.strip('.,!?।॥“”') == "हाईमा"
                and roman.strip('.,!?"') != "Haima"):
            raise CaptionError("Write the Hindi name हाईमा as Haima.")
        initial, actual = first_sound(native), first_sound(roman, roman=True)
        if initial and actual:
            compared += 1
            mismatches += initial != actual
    # Some borrowed words and regional spellings start differently in Roman letters.
    # A translated sentence has a substantially different sequence of word onsets.
    if compared and mismatches > compared * .35:
        raise CaptionError("The Roman words do not sound like the spoken line. Review the transliteration.")


def caption_track(folder, script, language, cues, closing_count, romanize=None, *, spoken=None):
    language = language.strip().title()
    if language.casefold() not in creative_references.LANGUAGES:
        raise CaptionError("Unsupported spoken language for Roman captions.")
    if not cues or type(closing_count) is not int or not 0 <= closing_count <= len(cues):
        raise CaptionError("Roman subtitles need the complete speech timeline.")
    prior = 0
    for word,start,end in cues:
        if (not isinstance(word,str) or len(word.split()) != 1 or not math.isfinite(start)
                or not math.isfinite(end) or not 0 <= start < end or start < prior-1e-7):
            raise CaptionError("Invalid source word or time for Roman subtitles.")
        prior = end
    words = list(spoken) if spoken is not None else [w for w,_,_ in cues]
    if len(words) != len(cues):
        raise CaptionError("The spoken form review must match the number of measured word cues.")
    if language == "English":
        try:
            creative_references.check_language(" ".join(words), "English")
        except ValueError as error:
            raise CaptionError("The English speech contains unexpected script.") from error
        return [[w,start,end] for w,(_,start,end) in zip(words,cues)], closing_count
    name = script.get("appName","")
    packet = {"spokenLanguage":language,"captionScript":"Latin","appName":name,"words":words,
              "brandPronunciation":"Haima" if script.get("appKey")=="hima" and language=="Hindi" else name,
              "ctaStartsAtWord":len(words)-closing_count+1 if closing_count else None}
    source = digest([VERSION,packet])
    path = Path(folder)/RECEIPT
    roman = None
    if path.is_file():
        try:
            rec = json.loads(path.read_text("utf8"))
            if (isinstance(rec,dict) and rec.get("source")==source
                    and rec.get("romanDigest")==digest(rec.get("roman"))):
                validate_words(rec.get("roman"),packet)
                roman = rec["roman"]
        except (ValueError,TypeError):
            pass
    if roman is None:
        if romanize is None:
            raise CaptionError("A Roman-script transcription is required for this take.")
        result = romanize(INSTRUCTION,packet,SCHEMA)
        roman = result.get("words") if isinstance(result,dict) else None
        validate_words(roman,packet)
        receipt = {"version":VERSION,"source":source,"language":language,"script":"Latin","spoken":words,
                   "roman":roman,"romanDigest":digest(roman)}
        with tempfile.NamedTemporaryFile(mode="w",dir=path.parent,encoding="utf8",delete=False) as f:
            pending = Path(f.name)
            json.dump(receipt,f,ensure_ascii=False,indent=2)
        try:
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)
    return [[w,start,end] for w,(_,start,end) in zip(roman,cues)], closing_count
