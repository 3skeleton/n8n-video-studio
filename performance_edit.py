"""Cut the original performance and animate its dialogue in Roman letters."""
from difflib import SequenceMatcher
import base64
import hashlib
from html import escape
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unicodedata
import creative_references
import editor
import performance_sound
import roman_subtitles

FORMATS=("9x16","1x1","16x9")
DELIVERY_SIZES={"9x16":(720,1280),"1x1":(720,720),"16x9":(1280,720)}
CTA_HOLD = 0.75
FRAME = 1 / 24
DISCLOSURE_STYLE = ("font:18px/1.3 StudioCaption,sans-serif;color:white;padding:3px 7px;"
                    "border-radius:4px;background:rgba(0,0,0,.28);text-shadow:0 1px 3px #333")
class ReviewNeeded(ValueError):pass

def normalized(text):
    return "".join(c for c in unicodedata.normalize("NFC",text).casefold() if c.isalpha() or unicodedata.category(c).startswith("M"))

def ff(*args):
    p=subprocess.run(["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-y",*map(str,args)],capture_output=True,timeout=360)
    if p.returncode:raise RuntimeError(p.stderr.decode("utf-8","replace")[-800:])

def fingerprint(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def reviewed_captions(clip, scene, language, folder, cache):
    """Read an editor's timed transcription of this exact, independently checked take."""
    path=folder/(clip.stem+"-reviewed-captions.json")
    if not path.is_file():
        return None
    rec=json.loads(path.read_text("utf-8"))
    digest=hashlib.sha256(scene["spoken"].encode("utf-8")).hexdigest()
    if (rec.get("sourceSha256")!=fingerprint(clip) or rec.get("asrSha256")!=fingerprint(cache)
            or rec.get("approvedScriptSha256")!=digest or rec.get("language")!=language
            or not rec.get("reviewReason") or not rec.get("words")):
        raise ReviewNeeded("Caption review belongs to another recording, transcription or script.")
    written=scene["spoken"]
    words=rec["words"]
    said=" ".join(w for w,_,_ in words)
    creative_references.check_language(said,language)
    if SequenceMatcher(None,normalized(written),normalized(said),autojunk=False).ratio()<.83:
        raise ReviewNeeded("The reviewed recording has a substantive change to the approved copy.")
    duration=editor.inspect_media(clip)
    prev=0
    for word,start,end in words:
        if len(word.split())!=1 or not prev<=start<end<=duration+.05:
            raise ReviewNeeded("Invalid reviewed word or timestamp.")
        prev=end
    return words

def words_for(clip,scene,language,folder):
    key=fingerprint(clip)
    cache=folder/(clip.stem+"-speech.json")
    if cache.exists() and (saved:=json.loads(cache.read_text("utf-8"))).get("source")==key:
        result=saved["asr"]
    else:
        base=editor.ROOT.parent/".tools/whisper"
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            out=Path(tmp)/"words";wave=Path(tmp)/"speech.wav"
            ff("-i",clip,"-ac",1,"-ar",16000,wave)
            subprocess.run([str(base/"Release/whisper-cli.exe"),"-m",str(base/"ggml-large-v3-turbo.bin"),"-f",str(wave),"-l","auto","-ml","1","-sow","-oj","-of",str(out),"-t","4"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=540)
            result=json.loads(out.with_suffix(".json").read_text("utf-8"))
            cache.write_text(json.dumps({"source":key,"asr":result},ensure_ascii=False),encoding="utf-8")
    if result["result"]["language"]!=creative_references.LANGUAGES[language.strip().casefold()][0]:raise ReviewNeeded("Audio language differs from the approved ad.")
    reviewed=reviewed_captions(clip,scene,language,folder,cache)
    if reviewed is not None:return reviewed
    actual=[(r["text"].strip(),r["offsets"]["from"]/1000,r["offsets"]["to"]/1000) for r in result["transcription"] if normalized(r["text"])]
    # Ignore a trailing recognizer filler only beyond the entire approved sentence.
    while actual and normalized(actual[-1][0]) in {"அம்ம்","அம்","um","hmm","ம்ம்ம்"}:actual.pop()
    approved=scene["spoken"].split()
    heard="".join(normalized(w) for w,_,_ in actual);written="".join(map(normalized,approved))
    if not heard or not written or any(len(w.split())>1 for w,_,_ in actual):raise ReviewNeeded("Word-level timings are unavailable.")
    try:creative_references.check_language(" ".join(w for w,_,_ in actual),language)
    except ValueError as e:raise ReviewNeeded(str(e)) from e
    expected_words = [normalized(word) for word in approved if normalized(word)]
    heard_words = [normalized(word) for word, _, _ in actual]
    if language.strip().casefold()=="hindi":
        # Local ASR sometimes joins the first "pe" to the app name ("हाई मापे पे").
        # Check the joined letters too; ordinary word-insertion alignment misses this case.
        echo = r"(?:हाई|हाइ|हाय)\s*मा\s*(?:पे|पर)\s+(?:पे|पर)(?=\s|$)"
        if len(re.findall(echo," ".join(heard_words))) > len(re.findall(echo," ".join(expected_words))):
            raise ReviewNeeded("Check the repeated Hindi syllable after the app name against the recording before editing.")
    for op, _, _, start, stop in SequenceMatcher(None, expected_words, heard_words, autojunk=False).get_opcodes():
        if op == "insert":
            extra = heard_words[start:stop]
            if extra and (heard_words[max(0,start-len(extra)):start] == extra or heard_words[stop:stop+len(extra)] == extra):
                raise ReviewNeeded("The recorded take repeats a word or phrase. Check the source before cutting.")
    align=SequenceMatcher(None,written,heard,autojunk=False)
    if align.ratio()<0.83:raise ReviewNeeded("Spoken words differ from the approved script; check the recording.")
    starts=[];stops=[]
    for w,start,stop in actual:
        token=normalized(w)
        starts.extend(start+(stop-start)*i/len(token) for i in range(len(token)))
        stops.extend(start+(stop-start)*(i+1)/len(token) for i in range(len(token)))
    mapping=[0]*(len(written)+1)
    for _,a,b,c,d in align.get_opcodes():
        if a==b:continue
        for i in range(a,b+1):mapping[i]=round(c+(d-c)*(i-a)/(b-a))
    cursor=0;words=[]
    for w in approved:
        nxt=cursor+len(normalized(w))
        if nxt>cursor:
            left,right=mapping[cursor],mapping[nxt]
            if right<=left:raise ReviewNeeded("A spoken word has no timing evidence in the recording.")
            # At a word boundary use the preceding sound's offset for its end and
            # the following sound's onset for its start. Those can be seconds apart.
            words.append([w,starts[left],stops[right-1]])
        cursor=nxt
    if any(not 0<=a<b for _,a,b in words):raise ReviewNeeded("Overlapping or missing speech timings.")
    return words

def check_raw(clips,folder,review):
    hashes=[fingerprint(p) for p in clips];receipt=folder/"raw-visual-review.json"
    if receipt.exists():
        prior=json.loads(receipt.read_text("utf-8"))
        if prior.get("sources")==hashes and prior.get("approved") is True:return
    images=[]
    for p in clips:
        dest=folder/(p.stem+"-review.jpg");duration=editor.inspect_media(p)
        ff("-i",p,"-vf",f"fps={12/duration:.6f},scale=180:-2,tile=4x3","-frames:v",1,dest)
        images.append("data:image/jpeg;base64,"+base64.b64encode(dest.read_bytes()).decode("ascii"))
    verdict=review(images)
    receipt.write_text(json.dumps({"sources":hashes,**verdict},ensure_ascii=False),encoding="utf-8")
    if verdict.get("approved") is not True:raise ReviewNeeded(verdict.get("reason","Visible scene defect."))

def review_test_frames(script, folder, images, model_name, call_model, cost_scope):
    """Review the actual source frames against this ad's approved cast and action."""
    from write_story_review import run_codex
    schema={"type":"object","additionalProperties":False,"required":["approved","reason"],
            "properties":{"approved":{"type":"boolean"},"reason":{"type":"string"}}}
    instruction=("Inspect the attached contact sheets left to right in chronological order. "
                 "Decide whether the real frames show a consistent, believable adult presenter, plausible location, "
                 "and recognizable action for the approved ad. Accept ordinary changes in gesture or camera framing. "
                 "Reject any material cast or action mismatch, identity switch, clearly distorted person or object, "
                 "invented app interface, floating palette codes, or conspicuous generated labels. Judge apparent adult "
                 "casting, never exact age or identity. Return a brief reason naming the observed person, place and action. "
                 "Use visual evidence only. Speech and word timing will be checked from the recording separately.")
    payload={"app":script["appName"],"cast":script.get("castBrief",""),
             "scenes":[scene["visual"] for scene in script["scenes"]]}
    try:
        response,_=call_model(model_name,instruction,payload,images=images,cost_scope=cost_scope,
            text={"format":{"type":"json_schema","name":"test_video_frame_review","strict":True,"schema":schema}})
        verdict=json.loads(response)
        engine=model_name
    except ValueError as error:
        if not any(code in str(error) for code in ("insufficient_quota","credit_balance_exhausted")):
            raise
        paths=[folder/f"scene-{position}-review.jpg" for position in range(1,len(images)+1)]
        if not paths or any(not path.is_file() for path in paths):
            raise ValueError("The review contact sheets are missing.")
        with tempfile.TemporaryDirectory(prefix="studio-frame-review-",ignore_cleanup_errors=True) as temp:
            verdict=run_codex(instruction+" Use the attached frames and return the requested verdict. Use no tools.",
                              payload,schema,Path(temp),paths)
        engine="Codex (signed-in)"
    if not isinstance(verdict,dict) or type(verdict.get("approved")) is not bool or not str(verdict.get("reason") or "").strip():
        raise ValueError("The visual reviewer returned an incomplete verdict.")
    return {**verdict,"reviewer":engine}

def spoken_token(word):
    return "".join(c for c in unicodedata.normalize("NFC", word).casefold()
                   if c.isalnum() or unicodedata.category(c).startswith("M"))


def check_stream_release(path, last_word_end, hold=CTA_HOLD):
    """The picture and the audible stream must both cover the complete closing beat."""
    streams = json.loads(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,start_time,duration",
         "-of", "json", str(path)], timeout=30
    ))["streams"]
    ends = {}
    for stream in streams:
        kind = stream["codec_type"]
        if kind in ("video", "audio") and kind not in ends:
            try:
                ends[kind] = float(stream.get("start_time", 0)) + float(stream["duration"])
            except (KeyError, ValueError):
                raise ReviewNeeded("The closing audio or picture duration could not be verified.")
    if ends.keys() != {"video", "audio"} or min(ends.values()) < last_word_end + hold - FRAME:
        raise ReviewNeeded("The recording cuts too close to the final CTA word. Review the ending or record a complete pickup.")
    return min(ends.values())


def closing_marks(clips, script, language, folder, words, hold=CTA_HOLD):
    """Replace interpolated CTA cues with actual observed (or source-reviewed) word marks."""
    scenes = script["scenes"]
    cta = script.get("cta") or re.split(r"(?<=[.!?।॥])\s+", scenes[-1]["spoken"].strip())[-1]
    expected = [t for w in cta.split() if (t := spoken_token(w))]
    # Record the CTA's share of each scene so old multi-shot ads can also be checked.
    script_words = [(i, token) for i, scene in enumerate(scenes)
                    for w in scene["spoken"].split() if (token := spoken_token(w))]
    suffix = script_words[-len(expected):]
    if not expected or [token for _, token in suffix] != expected:
        raise ReviewNeeded("The approved spoken script must end with the complete CTA.")
    counts = [0] * len(scenes)
    for i, _ in suffix:
        counts[i] += 1
    for i, count in enumerate(counts):
        if not count:
            continue
        clip = clips[i]
        cache = folder / (clip.stem + "-speech.json")
        observed = reviewed_captions(clip, scenes[i], language, folder, cache)
        if observed is None:
            raw = json.loads(cache.read_text("utf-8"))
            if raw["source"] != fingerprint(clip):
                raise ReviewNeeded("The speech evidence belongs to another recording.")
            observed = [(r["text"].strip(), r["offsets"]["from"]/1000, r["offsets"]["to"]/1000)
                        for r in raw["asr"]["transcription"] if spoken_token(r["text"])]
        marks = observed[-count:]
        approved = [t for j, t in suffix if j == i]
        surface_receipt = folder / (clip.stem + "-reviewed-captions.json")
        if surface_receipt.is_file():
            reviewed = json.loads(surface_receipt.read_text("utf-8"))
            forms = reviewed.get("ctaSurfaceForms", {})
            if forms:
                recorded = json.loads(cache.read_text("utf-8"))["asr"]["transcription"]
                # These source-reviewed forms keep the same invitation and place.
                # A receipt cannot replace any other word in the complete CTA.
                supported = {
                    "yappr": ("क्रिएटर","क्रिएटर्स",{"क्रिएटर्स","क्रियेटर्स","creators"}),
                    "blr_connect": ("बेंगलुरु","बैंगलोर",{"बैंगलोर","बेंगलोर","बैंगलूर","बैंग्लोर","बागलोर","bangalore"}),
                }
                key, actual, recognizable = supported.get(script.get("appKey"), ("","",set()))
                found = {spoken_token(w["text"]) for w in recorded[-count-2:]}
                if (language.casefold() != "hindi" or not key or forms != {key:actual} or key not in approved
                        or not reviewed.get("independentEvidence") or found.isdisjoint(recognizable)):
                    raise ReviewNeeded("This CTA wording has no supported, source-reviewed equivalent.")
                approved = [forms.get(token, token) for token in approved]
        if ([spoken_token(w) for w, _, _ in marks] != approved or
                [spoken_token(w) for w, _, _ in words[i][-count:]] != approved):
            raise ReviewNeeded("The actual closing words differ from the approved CTA. Listen to the source and verify a correction or pickup.")
        before = words[i][:-count]
        if before and before[-1][2] > marks[0][1]:
            # The general aligner may extend a preceding caption up to the next estimated onset.
            before[-1] = [before[-1][0], before[-1][1], marks[0][1]]
            if before[-1][1] >= before[-1][2]:
                raise ReviewNeeded("The word before the CTA overlaps its observed onset.")
        previous_end = before[-1][2] if before else 0
        for (_, start, end), (word, _, _) in zip(marks, words[i][-count:]):
            if not previous_end <= start < end:
                raise ReviewNeeded("The spoken CTA has missing or overlapping word marks.")
            before.append([word, start, end])
            previous_end = end
        words[i] = before
    check_stream_release(clips[-1], words[-1][-1][2], hold)
    return counts


def audio_hash(path):
    return subprocess.check_output(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0",
         "-c:a", "pcm_s16le", "-f", "hash", "-hash", "sha256", "-"], timeout=90
    ).strip()


def speech_windows(clip, words, duration, release):
    """Return source in/out points and their word groups; never cut into a timed word."""
    if not words or words[0][1] < 0 or words[-1][2] > duration + FRAME:
        raise ReviewNeeded("The take has no usable speech boundaries.")
    if any(a >= b or (i and a < words[i-1][2] - .001) for i, (_, a, b) in enumerate(words)):
        raise ReviewNeeded("The take has overlapping or reversed speech boundaries.")

    # When a reviewer has bound these exact marks to the recording, room noise
    # between the marks is safe to cut. Automatic marks need acoustic support.
    reviewed = clip.with_name(clip.stem+"-reviewed-captions.json")
    trusted = False
    if reviewed.is_file():
        receipt = json.loads(reviewed.read_text("utf-8"))
        trusted = receipt.get("words") == words and receipt.get("sourceSha256") == fingerprint(clip)
    quiet = []
    if not trusted:
        report = subprocess.run(
            ["ffmpeg","-nostdin","-hide_banner","-nostats","-i",str(clip),"-map","0:a:0",
             "-af","silencedetect=n=-35dB:d=0.20","-f","null","-"],
            capture_output=True,text=True,check=True,timeout=90,
        ).stderr
        quiet = [(float(a),float(b)) for a,b in re.findall(
            r"silence_start: ([\d.]+)[^\n]*\n[^\n]*silence_end: ([\d.]+)",report)]

    lead_in, breath_out = .09, .14
    first, last = words[0][1], words[-1][2]
    start = max(0, first - lead_in)
    end = min(duration, last + release)
    if not trusted:
        opening = next((b for a,b in quiet if a <= FRAME), 0)
        start = min(start, max(0, opening - lead_in))
        closing = next((a for a,b in reversed(quiet) if b >= duration - FRAME), duration)
        end = min(duration, max(end, closing + .10))
        if first - start > .65 or end - last > release + .60:
            raise ReviewNeeded("Check the first or last spoken word against the recording before trimming the take.")

    windows = []
    first_word = 0
    for i in range(1, len(words)):
        before, after = words[i-1][2], words[i][1]
        if after - before <= .48:
            continue
        # Leave an audible breath on both sides of a real break, including inside the CTA.
        left, right = before + breath_out, after - lead_in
        if not trusted:
            overlaps = [(max(a,left),min(b,right)) for a,b in quiet if a < right and b > left]
            left,right = max(overlaps, key=lambda x: x[1]-x[0], default=(left,left))
            if after-before-max(0,right-left) > .70:
                raise ReviewNeeded("An apparent long pause contains unverified audio. Check its word boundaries.")
        if right - left <= .15:
            continue
        windows.append((start, left, words[first_word:i]))
        start, first_word = right, i
    windows.append((start, end, words[first_word:]))
    if not trusted:
        # ASR can place words across a silent stretch. Those offsets cannot be
        # used to make a speech-safe cut or synchronize translated captions.
        for a,b in quiet:
            if any(min(b, right) - max(a, left) > .85 for left,right,_ in windows):
                raise ReviewNeeded("Sustained quiet overlaps the speech timing. Check the take before making the cut.")
    return windows


def cut_timeline(clips,all_words,folder,closing_counts=None,hold=CTA_HOLD,scale=1):
    pieces=[];captions=[];at=0.
    for shot,(clip,words) in enumerate(zip(clips,all_words)):
        duration = editor.inspect_media(clip)
        release = hold if shot == len(clips)-1 else .14
        for start,end,group in speech_windows(clip,words,duration,release):
            # Round outwards so neither a first consonant nor a final syllable
            # is clipped. Whole frame boundaries also keep successive cuts in sync.
            start = math.floor(start / FRAME) * FRAME
            end = min(duration, math.ceil(end / FRAME) * FRAME)
            length = end-start
            piece=folder/f"cut-{len(pieces)}.mp4"
            ff("-ss",f"{start:.4f}","-i",clip,"-t",f"{length:.4f}","-vf",f"scale={720*scale}:{1280*scale},setsar=1,fps=24","-af","aresample=48000","-c:v","libx264","-threads",3,"-preset","veryfast","-crf",17,"-c:a","aac","-ar",48000,"-ac",2,piece)
            pieces.append((piece,length,shot))
            captions.extend([w,at+max(0,a-start),at+min(length,b-start)] for w,a,b in group)
            at+=length
    if not pieces:raise ReviewNeeded("No spoken performance to edit.")
    target=folder/"performance.mp4"
    if len(pieces)==1:shutil.copyfile(pieces[0][0],target)
    else:
        args=[];graph=[];clock=0;prev="v0"
        for i,(piece,length,shot) in enumerate(pieces):
            args+=["-i",piece];graph.extend([f"[{i}:v]fps=24,format=yuv420p,setsar=1,settb=AVTB,tpad=stop_mode=clone:stop_duration=0.125[v{i}]",f"[{i}:a]apad,atrim=duration={length:.5f}[a{i}]"])
            if i:
                # Keep the same actor sharp across a pause cut. Crossfade only
                # when the approved scene itself changes.
                transition = "custom:expr=B" if shot == pieces[i-1][2] else "fade"
                graph.append(f"[{prev}][v{i}]xfade=transition={transition}:duration=0.125:offset={clock:.5f}[x{i}]");prev=f"x{i}"
            clock+=length
        graph.append("".join(f"[a{i}]" for i in range(len(pieces)))+f"concat=n={len(pieces)}:v=0:a=1[audio]")
        ff("-filter_complex_threads",2,*args,"-filter_complex",";".join(graph),"-map",f"[{prev}]","-map","[audio]","-t",f"{clock:.5f}","-c:v","libx264","-threads",3,"-preset","veryfast","-crf",17,"-c:a","aac",target)
    return captions,at

def composition(folder,words,duration,language="Tamil",closing_count=0,*,latin_script=False,opening=None,scale=1):
    spans=[];anim=[];groups=[];current=[]
    hook, hook_animation = performance_sound.opening_layer(opening)
    audio_src = "verified-mix.m4a" if opening else "performance.mp4"
    picture_src = "hooked-picture.mp4" if opening and opening["kind"]=="detail" else "performance.mp4"
    closing_index = len(words)-closing_count
    for index,word in enumerate(words):
        new_phrase = current and (len(current)>=3 or sum(len(c[0]) for c in current)+len(word[0])>26 or word[1]-current[-1][2]>.28)
        if current and (index == closing_index or (index < closing_index and new_phrase)):
            groups.append(current);current=[]
        current.append(word)
    if current:groups.append(current)
    for i,group in enumerate(groups):
        start=group[0][1];end=min(duration,group[-1][2]+.08,groups[i+1][0][1] if i+1<len(groups) else duration)
        if closing_count and i == len(groups)-1:
            end = duration
        tokens=[]
        for j,(word,a,b) in enumerate(group):
            ident=f"w{i}-{j}";tokens.append(f'<span id="{ident}" class="word">{escape(word)}</span>')
            anim.append(f'tl.to("#{ident}",{{opacity:1,y:0,duration:{min(.10,max(.03,b-a)):.3f},ease:"power2.out"}},{a:.4f});')
        spans.append(f'<div id="cap-{i}" class="clip caption" data-start="{start:.4f}" data-duration="{max(.02,end-start):.4f}" data-track-index="2"><span class="line">{" ".join(tokens)}</span></div>')
    lang_code=creative_references.LANGUAGES[language.strip().casefold()][0]
    if latin_script and lang_code != "en":
        lang_code += "-Latn"
    html=f'''<!doctype html><html lang="{lang_code}"><head><meta charset="utf-8"><script src="gsap.min.js"></script><style>
    @font-face{{font-family:StudioCaption;src:url("caption.ttf") format("truetype");font-weight:100 900}}*{{box-sizing:border-box}}html,body,#master{{width:720px;height:1280px;margin:0;overflow:hidden;background:#000}}#master{{position:relative;color:white;font-family:StudioCaption,sans-serif}}
    video{{position:absolute;inset:0;width:100%;height:100%}}.caption{{position:absolute;bottom:19%;left:7%;width:86%;text-align:center}}.line{{display:inline-block;max-width:100%;background:rgba(16,16,16,.28);border-radius:12px;padding:5px 14px 10px;line-height:1.45;font-size:38px;font-weight:600;text-shadow:0 2px 5px rgba(0,0,0,.8)}}.word{{display:inline-block;opacity:0;transform:translateY(4px);color:white}}</style></head><body>
    <div id="master" data-composition-id="master" data-width="720" data-height="1280" data-start="0" data-duration="{duration:.4f}">
    <video id="picture" class="clip" muted src="{picture_src}" data-start="0" data-duration="{duration:.4f}" data-track-index="0"></video>
    <audio id="speech" class="clip" src="{audio_src}" data-start="0" data-duration="{duration:.4f}" data-track-index="1"></audio>
    {hook}<style>.caption{{z-index:2}}</style>{''.join(spans)}</div>
    <script>window.__timelines=window.__timelines||{{}};const tl=gsap.timeline({{paused:true}});{hook_animation}{''.join(anim)}window.__timelines.master=tl;</script></body></html>'''
    if scale==3:
        html=html.replace("width:720px;height:1280px","width:2160px;height:3840px")
        html=html.replace('data-width="720" data-height="1280"','data-width="2160" data-height="3840"')
        html=html.replace("font-size:38px","font-size:114px").replace("padding:5px 14px 10px","padding:15px 42px 30px")
    (folder/"index.html").write_text(html,encoding="utf-8")
    shutil.copyfile(creative_references.caption_font("English" if latin_script else language),folder/"caption.ttf")
    shutil.copyfile(editor.ROOT/"node_modules/gsap/dist/gsap.min.js",folder/"gsap.min.js")

def canvas_graph(w,h):
    return (f"[0:v]split[back][front];[back]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
            f"gblur=sigma=36,eq=brightness=-0.12,setsar=1[bg];[front]scale=-2:{h},setsar=1[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2[out]")

def adapt(master,dest,w,h):
    graph=canvas_graph(w,h)
    ff("-filter_complex_threads",2,"-i",master,"-filter_complex",graph,"-map","[out]","-map","0:a:0","-c:a","copy","-c:v","libx264","-threads",3,"-preset","veryfast","-crf",17,"-movflags","+faststart",dest)

def finish_canvas(project,portrait,fmt,duration):
    width,height=DELIVERY_SIZES[fmt]
    project.mkdir()
    if fmt=="9x16":shutil.copyfile(portrait,project/"picture.mp4")
    else:adapt(portrait,project/"picture.mp4",width,height)
    shutil.copyfile(creative_references.caption_font("English"),project/"caption.ttf")
    shutil.copyfile(editor.ROOT/"node_modules/gsap/dist/gsap.min.js",project/"gsap.min.js")
    html=f'''<!doctype html><html><head><meta charset="utf-8"><script src="gsap.min.js"></script><style>
    @font-face{{font-family:StudioCaption;src:url("caption.ttf") format("truetype")}}
    *{{box-sizing:border-box}}html,body,#delivery{{width:{width}px;height:{height}px;margin:0;overflow:hidden}}
    #delivery{{position:relative;background:black}}#picture{{position:absolute;inset:0;width:100%;height:100%}}
    #disclosure{{position:absolute;right:3%;bottom:3%;{DISCLOSURE_STYLE}}}
    </style></head><body><main id="delivery" data-composition-id="delivery" data-width="{width}" data-height="{height}" data-start="0" data-duration="{duration:.6f}">
    <video id="picture" class="clip" muted src="picture.mp4" data-start="0" data-duration="{duration:.6f}" data-track-index="0"></video>
    <span id="disclosure" class="clip" data-start="0" data-duration="{duration:.6f}" data-track-index="1">AI generated</span>
    </main><script>window.__timelines=window.__timelines||{{}};
    window.__timelines.delivery=gsap.timeline({{paused:true}}).to({{}},{{duration:{duration:.6f}}});</script></body></html>'''
    (project/"index.html").write_text(html,encoding="utf-8")
    editor.hyper(project,"lint")
    editor.hyper(project,"render","--fps","24","--workers","1","--quality","standard","--output",project/"picture-only.mp4")
    output=project/f"final-{fmt}.mp4"
    ff("-i",project/"picture-only.mp4","-i",portrait,"-map","0:v:0","-map","1:a:0","-c","copy","-movflags","+faststart",output)
    if abs(editor.inspect_media(output)-duration)>.12:raise ValueError("Delivery duration mismatch.")
    return output

def disclosure_asset():
    """Render the existing static HyperFrames label to reusable straight-alpha pixels."""
    markup = f'''<!doctype html><html><head><meta charset="utf-8"><script src="gsap.min.js"></script><style>
    @font-face{{font-family:StudioCaption;src:url("caption.ttf") format("truetype")}}
    *{{box-sizing:border-box}}html,body,#label{{width:192px;height:48px;margin:0;overflow:hidden;background:transparent}}
    #label{{position:relative}}#disclosure{{position:absolute;right:0;bottom:0;{DISCLOSURE_STYLE}}}
    </style></head><body><main id="label" data-composition-id="label" data-width="192" data-height="48" data-start="0" data-duration="0.04">
    <span id="disclosure" class="clip" data-start="0" data-duration="0.04" data-track-index="1">AI generated</span>
    </main><script>window.__timelines=window.__timelines||{{}};
    window.__timelines.label=gsap.timeline({{paused:true}}).to({{}},{{duration:0.04}});</script></body></html>'''
    font = creative_references.caption_font("English")
    identity = hashlib.sha256((markup+fingerprint(font)+fingerprint(editor.ROOT/"package-lock.json")).encode()).hexdigest()
    cache = editor.ROOT/"deliveries"/".edit-assets"
    cache.mkdir(parents=True,exist_ok=True)
    asset = cache/("disclosure-"+identity+".png")
    if asset.is_file():return asset
    with tempfile.TemporaryDirectory(dir=cache,prefix="disclosure-") as temp:
        project=Path(temp)
        (project/"index.html").write_text(markup,"utf-8")
        shutil.copyfile(font,project/"caption.ttf")
        shutil.copyfile(editor.ROOT/"node_modules/gsap/dist/gsap.min.js",project/"gsap.min.js")
        editor.hyper(project,"lint")
        editor.hyper(project,"render","--fps","24","--workers","1","--format","png-sequence","--output",project/"frames")
        frame,=sorted((project/"frames").glob("*.png"))
        rgba=subprocess.check_output(["ffmpeg","-v","error","-i",str(frame),"-f","rawvideo","-pix_fmt","rgba","pipe:1"],timeout=30)
        alpha=rgba[3::4]
        if (len(alpha)!=192*48 or alpha[0]!=0 or max(alpha)<250 or not any(60<a<85 for a in alpha)):
            raise ValueError("HyperFrames did not produce the transparent disclosure, text and translucent label background.")
        frame.replace(asset)
    return asset

def stamp_canvas(project,portrait,fmt,duration,label,scale=1):
    """Package the edited portrait in this frame, using the same HyperFrames label at its own bottom right."""
    project.mkdir()
    width,height=(n*scale for n in DELIVERY_SIZES[fmt])
    picture="[0:v]setsar=1[out]" if fmt=="9x16" else canvas_graph(width,height)
    graph=picture+f";[out][1:v]overlay=x=W-w-{round(.03*width)}:y=H-h-{round(.03*height)}:format=auto,format=yuv420p[final]"
    output=project/f"final-{fmt}.mp4"
    ff("-filter_complex_threads",2,"-i",portrait,"-i",label,"-filter_complex",graph,"-map","[final]","-map","0:a:0",
       "-c:a","copy","-c:v","libx264","-threads",3,"-preset","veryfast","-crf",17,"-movflags","+faststart",output)
    if abs(editor.inspect_media(output)-duration)>.12:raise ValueError("Delivery duration mismatch.")
    return output

def render(folder,script,language,review,*,published=False,hold=CTA_HOLD,static_disclosure=False,romanize=None):
    clips=[folder/f"scene-{i+1}.mp4" for i in range(len(script["scenes"]))]
    scale=3 if script.get("videoResolution")=="4k" or (folder.parent/"native-4k").exists() else 1
    if scale==3:
        for clip in clips:
            dimensions=subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0","-show_entries","stream=width,height","-of","csv=p=0",str(clip)],text=True).strip()
            if dimensions!="2160,3840":
                raise ReviewNeeded("Expected a native 2160x3840 portrait, received "+dimensions)
    check_raw(clips,folder,review)
    for i,source in enumerate(clips):
        manifest=folder/(source.stem+"-audio-edit.json")
        if manifest.is_file():
            record=json.loads(manifest.read_text("utf-8"))
            edited=folder/(source.stem+"-audio-edit.mp4")
            if (record.get("sourceSha256")!=fingerprint(source) or not edited.is_file()
                    or record.get("editedSha256")!=fingerprint(edited) or not record.get("reason")):
                raise ReviewNeeded("The audio edit does not match its verified source and receipt.")
            clips[i]=edited
    words=[words_for(p,s,language,folder) for p,s in zip(clips,script["scenes"])]
    if script.get("appKey")=="hima" and language.strip().casefold()=="hindi":
        import particle_review
        for clip, spoken_words in zip(clips,words):
            issue = particle_review.check(clip,spoken_words,folder,editor.ROOT.parent/".tools/whisper",ff)
            if issue:
                raise ReviewNeeded(issue)
    master=folder/"final-9x16.mp4"
    receipt=folder/"hyperframes-export.json"
    inputs={"layout":"bottom-right-v1","sources":[fingerprint(p) for p in clips],"language":language,"captions":words}
    if scale==3:
        inputs["resolution"]="4k"
    visible = script.get("subtitles") is not False
    if not visible:
        inputs["subtitles"]=False
    if visible and language.strip().casefold() not in {"tamil","english"}:
        inputs["captionFont"]=fingerprint(creative_references.caption_font(language))
    saved=json.loads(receipt.read_text("utf-8")) if receipt.exists() else {}
    def already_exported():
        return saved.get("inputs")==inputs and all((folder/f"final-{fmt}.mp4").is_file() and
                fingerprint(folder/f"final-{fmt}.mp4")==saved.get("outputs",{}).get(fmt) for fmt in FORMATS)
    # Only a published export may reuse a receipt that predates the closing check.
    if published and already_exported():return master
    closing_counts = closing_marks(clips, script, language, folder, words,hold)
    raw_opening = folder/"scene-1.mp4"
    opening = performance_sound.opening_plan(folder, fingerprint(raw_opening))
    inputs["soundDesign"] = {"version":performance_sound.VERSION,"opening":opening,"scoreTitle":script.get("title","")}
    inputs["closingPolicy"] = {"version":1, "cta":script.get("cta"), "holdSeconds":hold}
    inputs.update(editPolicy="continuous-performance-v2",appName=script.get("appName"))
    roman_file = folder/roman_subtitles.RECEIPT
    if visible:
        try:
            heard_words=roman_subtitles.reviewed_words(clips,words)
        except roman_subtitles.CaptionError as error:
            raise ReviewNeeded(str(error)) from error
        inputs.update(subtitleLanguage=language,subtitleScript="Latin",
                      subtitleVersion=roman_subtitles.VERSION,spokenForms=heard_words,
                      captionFont=fingerprint(creative_references.caption_font("English")))
        if roman_file.is_file():
            inputs["romanSubtitleReceipt"] = fingerprint(roman_file)
    if already_exported():return master
    with tempfile.TemporaryDirectory(dir=folder,prefix="edit-") as d:
        tmp=Path(d)
        cues,duration=cut_timeline(clips,words,tmp,closing_counts,hold,scale)
        captions, closing_words = [], 0
        if visible:
            try:
                captions, closing_words = roman_subtitles.caption_track(
                    folder, script, language, cues, sum(closing_counts), romanize, spoken=heard_words)
            except roman_subtitles.CaptionError as error:
                raise ReviewNeeded(str(error)) from error
            if roman_file.is_file():
                inputs["romanSubtitleReceipt"] = fingerprint(roman_file)
        performance_sound.prepare_opening(tmp,raw_opening,opening,ff,editor.inspect_media)
        mix, sound_receipt = performance_sound.sound_mix(tmp,script,cues,duration,opening)
        composition(tmp,captions,duration,language,closing_words,latin_script=True,opening=opening,scale=scale)
        editor.hyper(tmp,"lint")
        portrait=tmp/"edited-portrait.mp4"
        composed=tmp/"composed.mp4"
        editor.hyper(tmp,"render","--fps","24","--workers","1","--quality","standard","--output",composed)
        # Keep the sample-aligned master mix through every crop and package.
        ff("-i",composed,"-i",mix,"-map","0:v:0","-map","1:a:0","-c","copy","-movflags","+faststart",portrait)
        encoded=editor.inspect_media(portrait)
        if abs(encoded-duration)>.25:raise ValueError("Master duration mismatch.")
        if static_disclosure or scale==3:
            badge=disclosure_asset()
            if scale==3:
                ff("-i",badge,"-vf","scale=iw*3:ih*3:flags=lanczos",tmp/"label.png")
                badge=tmp/"label.png"
            outputs={fmt:stamp_canvas(tmp/fmt,portrait,fmt,encoded,badge,scale) for fmt in FORMATS}
        else:
            outputs={fmt:finish_canvas(tmp/fmt,portrait,fmt,encoded) for fmt in FORMATS}
        verified_audio = audio_hash(mix)
        for output in outputs.values():
            check_stream_release(output,cues[-1][2],hold)
            if audio_hash(output) != verified_audio:
                raise ReviewNeeded("The export audio differs from the verified performance timeline.")
        hashes={fmt:fingerprint(path) for fmt,path in outputs.items()}
        for fmt,path in outputs.items():path.replace(folder/f"final-{fmt}.mp4")
        for name, timing in (("speech-timing.json",cues),("caption-timing.json",captions)):
            staged = tmp/name
            staged.write_text(json.dumps(timing,ensure_ascii=False),encoding="utf-8")
            staged.replace(folder/name)
        sound_receipt["exportAudioSha256"] = verified_audio.decode("ascii").split("=")[-1]
        stamp=tmp/receipt.name
        stamp.write_text(json.dumps({"inputs":inputs,"outputs":hashes,"sound":sound_receipt},ensure_ascii=False),encoding="utf-8")
        stamp.replace(receipt)
    return master
