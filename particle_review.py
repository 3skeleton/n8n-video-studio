"""Check the small Hindi particle that whole-take transcription can merge into Haima."""
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path


NAME = re.compile(r"(?:हाई|हाइ|हाय)मा")
DOUBLE = re.compile(r"(?:मा\s*(?:पे|पर)|(?:^|\s)(?:पे|पर))\s+(?:पे|पर)(?=\s|$)")


def check(clip, words, folder, tool_dir, ff):
    """Return a review reason only for a second particle observed in a source phrase."""
    checks = []
    for index in range(len(words)-1):
        if not NAME.fullmatch(words[index][0]) or words[index+1][0] not in {"पर","पे"}:
            continue
        if index+2 < len(words) and words[index+2][0] in {"पर","पे"}:
            continue
        stop = index+1
        while stop+1 < len(words) and words[stop+1][1]-words[stop][2] < .42 and (
                words[stop+1][2]-words[index][1] < 3 and not words[stop][0].endswith(("।",".","?","!"))):
            stop += 1
        checks.append((index, round(words[index][1],3), round(words[stop][2],3)))
    if not checks:
        return None
    model = tool_dir/"ggml-small.bin"
    if not model.is_file():
        model = tool_dir/"ggml-large-v3-turbo.bin"
    with clip.open("rb") as stream:
        source = hashlib.file_digest(stream,"sha256").hexdigest()
    verified = {}
    reviewed_path = folder/(clip.stem+"-reviewed-captions.json")
    if reviewed_path.is_file():
        reviewed = json.loads(reviewed_path.read_text("utf-8"))
        if reviewed.get("sourceSha256")==source and reviewed.get("words")==words:
            for item in reviewed.get("brandParticleReviews",[]):
                if (isinstance(item,dict) and item.get("heardParticleCount")==1
                        and re.fullmatch("[0-9a-f]{64}",item.get("evidenceSha256",""))
                        and item.get("text") and item.get("reason")):
                    verified[item["wordIndex"]] = item
    inputs = {"version":2,"source":source,"windows":[list(c) for c in checks],"model":model.name,
              "spotReview":[verified[index]["evidenceSha256"] for index,_,_ in checks if index in verified]}
    receipt = folder/(clip.stem+"-brand-speech-check.json")
    result = json.loads(receipt.read_text("utf-8")) if receipt.is_file() else {}
    if result.get("inputs") != inputs:
        lines = []
        with tempfile.TemporaryDirectory(dir=folder) as work:
            temp = Path(work)
            for index, start, end in checks:
                if index in verified:
                    lines.append(verified[index]["text"])
                    continue
                wave, prefix = temp/f"words-{index}.wav", temp/f"asr-{index}"
                ff("-ss",start,"-i",clip,"-t",round(end-start+.02,3),"-map","0:a:0","-ac",1,"-ar",16000,wave)
                subprocess.run([str(tool_dir/"Release/whisper-cli.exe"),"-m",str(model),"-f",str(wave),
                                "-l","hi","-ml","1","-sow","-oj","-of",str(prefix),"-t","3"],
                               check=True,capture_output=True,timeout=300)
                raw = json.loads(prefix.with_suffix(".json").read_text("utf-8"))["transcription"]
                lines.append(" ".join(item["text"].strip() for item in raw).strip())
        result = {"inputs":inputs,"phrases":lines}
        pending = receipt.with_suffix(".tmp")
        pending.write_text(json.dumps(result,ensure_ascii=False,indent=2),"utf-8")
        pending.replace(receipt)
    for (index, start, _), line in zip(checks,result["phrases"], strict=True):
        if DOUBLE.search(line) and index not in verified:
            return f"Check the repeated particle after Haima at {start:.2f}s against the source picture and voice."
    return None
