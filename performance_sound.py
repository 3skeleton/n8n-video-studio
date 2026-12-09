"""Prepare a source-bound opening shot and an original music/foley mix for a Studio edit."""
from array import array
import hashlib
import json
import math
from pathlib import Path
import random
import subprocess


VERSION = "source-hook-acoustic-bed-v2"
RATE = 48000
TAU = 2 * math.pi


def opening_plan(folder, raw_digest):
    record = folder / "opening-detail.json"
    if not record.exists():
        return {"kind":"performance", "duration":.5, "effect":"soft brush", "effectTime":.055}
    cue = json.loads(record.read_text("utf-8"))
    if cue.get("sourceSha256") != raw_digest or not cue.get("description"):
        raise ValueError("Opening detail needs to match the reviewed first source clip.")
    x,y,size = cue["crop"]
    if (not 0 < size <= 1 or not 0 <= x <= 1-size or not 0 <= y <= 1-size+.00001
            or not 0 <= cue["start"] or not .25 <= cue["duration"] <= .8
            or cue["effect"] not in ("cup tap","soft brush")
            or not 0 <= cue["effectTime"] < cue["duration"]):
        raise ValueError("Invalid framing, source time or sound cue for the opening detail.")
    return {**cue,"kind":"detail"}


def prepare_opening(tmp, raw, opening, ff, inspect_media):
    if opening["kind"] != "detail":
        return
    if inspect_media(raw) + 1/24 < opening["start"] + opening["duration"]:
        raise ValueError("The selected opening action falls outside the first source clip.")
    x,y,size = opening["crop"]
    crop = f"crop=trunc(iw*{size}/2)*2:trunc(ih*{size}/2)*2:iw*{x}:ih*{y}"
    ff("-ss",opening["start"],"-i",raw,"-t",opening["duration"],"-an","-vf",
       crop+",scale=720:1280:flags=lanczos,setsar=1,fps=24","-c:v","libx264",
       "-threads",2,"-preset","veryfast","-crf",17,"-pix_fmt","yuv420p",tmp/"opening.mp4")
    # Cover the original opening frames, never insert time. Flattening the silent
    # insert leaves the browser one decode timeline and one separately verified mix.
    ff("-filter_complex_threads",1,"-i",tmp/"performance.mp4","-i",tmp/"opening.mp4",
       "-filter_complex","[0:v][1:v]overlay=eof_action=pass:repeatlast=0:shortest=0[out]",
       "-map","[out]","-an","-r",24,"-c:v","libx264","-threads",2,"-preset","veryfast",
       "-crf",17,"-pix_fmt","yuv420p",tmp/"hooked-picture.mp4")


def opening_layer(opening):
    if not opening:
        return "", ""
    duration = opening["duration"]
    if opening["kind"] == "detail":
        return "", ""
    # The first approved scene supplies the performance hook for footage without a reviewed insert.
    return "", (f'tl.fromTo("#picture",{{scale:1.085,transformOrigin:"50% 44%"}},'
                f'{{scale:1,duration:{duration:.4f},ease:"power2.out",immediateRender:true}},0);')


def add_note(stem, at, midi, seconds, level):
    """A soft picked-string voice with a quick body resonance and a damped release."""
    begin = int(at*RATE)
    count = min(len(stem)-begin, int(seconds*RATE))
    freq = 440 * 2**((midi-69)/12)
    for i in range(max(0,count)):
        t = i/RATE
        phase = TAU*freq*t
        attack = min(1,t/.012)
        release = min(1,(count-i)/(.07*RATE))
        tone = math.sin(phase) + .23*math.exp(-4*t)*math.sin(2*phase) + .09*math.sin(3*phase)
        stem[begin+i] += level * attack * release * math.exp(-3.7*t) * tone


def original_stems(frames, seed, opening):
    music = array("f",[0])*frames
    effect = array("f",[0])*frames
    rng = random.Random(seed)
    transpose = rng.choice((-2,0,2,3))
    beat = 60/rng.choice((86,88,92))
    chords = ((50,57,62,66,69),(47,54,62,66,69),(43,55,59,62,66),(45,57,61,64,71))
    for bar in range(math.ceil(frames/(RATE*beat*4))):
        chord = chords[bar % len(chords)]
        for offset,degree,level in ((0,0,.68),(0,2,.48),(.52,4,.29),(1.52,3,.43),
                                    (2.02,1,.55),(2.53,2,.38),(3.50,4,.33)):
            add_note(music,(4*bar+offset)*beat,chord[degree]+transpose,1.18,level)
    begin = round(opening["effectTime"]*RATE)
    length = min(frames-begin,round(.26*RATE))
    previous_noise = 0
    for i in range(max(0,length)):
        t = i/RATE
        noise = rng.uniform(-1,1)
        if opening["effect"] == "cup tap":
            hit = sum(a*math.sin(TAU*f*t)*math.exp(-t/k) for f,a,k in
                      ((948,.75,.071),(1561,.31,.044),(2573,.20,.027)))
            hit += .22*noise*math.exp(-t/.009)
        else:
            hit = (noise-previous_noise) * math.exp(-((t-.045)/.030)**2)
        previous_noise = noise
        effect[begin+i] = hit*min(1,t/.002)*min(1,(length-i)/(.006*RATE))
    return music,effect


def sound_mix(tmp, script, cues, duration, opening):
    """Add two non-vocal stems to the dry stereo track at the same sample positions."""
    performance = tmp/"performance.mp4"
    raw = subprocess.check_output(["ffmpeg","-nostdin","-v","error","-i",str(performance),
        "-map","0:a:0","-ar",str(RATE),"-ac","2","-f","f32le","-"],timeout=90)
    dry = array("f")
    dry.frombytes(raw)
    frames = min(len(dry)//2, round(duration*RATE))
    voiced = [(max(0,int(a*RATE)),min(frames,int(b*RATE))) for _,a,b in cues]
    energy = sum(dry[2*i]**2+dry[2*i+1]**2 for first,last in voiced for i in range(first,last))
    speech_rms = math.sqrt(energy/max(1,2*sum(last-first for first,last in voiced)))
    if speech_rms < .0001:
        raise ValueError("The edited voice is too quiet to build the sound mix.")
    seed = hashlib.sha256((script.get("appName","")+script.get("title","")).encode()).hexdigest()
    music,effect = original_stems(frames,seed,opening)
    music_rms = math.sqrt(sum(x*x for x in music)/frames)
    music_gain = .205*speech_rms/max(.00001,music_rms)
    effect_gain = min(.13,.53*speech_rms)/max(.00001,max(abs(x) for x in effect))
    mix = array("f")
    cue_index=0
    bed_energy=0.
    effect_peak=0.
    for i in range(frames):
        t = i/RATE
        while cue_index<len(cues)-1 and t>cues[cue_index][2]:
            cue_index+=1
        # Duck into each line and release gradually through its following breath.
        a,b = cues[cue_index][1:]
        prev = cues[cue_index-1][2] if cue_index else -1
        before = max(0,min(1,1+(t-a)/.07)) if t<=b else max(0,1-(t-b)/.22)
        after = max(0,1-(t-prev)/.22) if t>=prev else 0
        duck = 1-.47*max(before,after)
        fade = min(1,t/.055,max(0,(duration-t)/.42))
        bed = music[i]*music_gain*duck*fade
        foley = effect[i]*effect_gain
        bed_energy += bed*bed
        effect_peak=max(effect_peak,abs(foley))
        mix.extend((dry[2*i]+bed+foley,dry[2*i+1]+bed+foley))
    peak=max(abs(x) for x in mix)
    gain=min(1,.96/max(.001,peak))
    if gain<1:
        for i in range(len(mix)):
            mix[i]*=gain
    target = tmp/"verified-mix.m4a"
    result=subprocess.run(["ffmpeg","-nostdin","-v","error","-y","-f","f32le","-ar",str(RATE),
        "-ac","2","-i","-","-c:a","aac","-b:a","192k","-movflags","+faststart",str(target)],
        input=mix.tobytes(),capture_output=True,timeout=180)
    if result.returncode:
        raise RuntimeError("The verified sound mix could not be encoded: "+result.stderr.decode(errors="replace")[-350:])
    def db(value):
        return round(20*math.log10(max(value,.0000001)),2)
    return target, {"version":VERSION, "opening":opening,"score":"original picked-string instrumental",
        "sampleRate":RATE,"frames":frames,"speechOffsetSamples":0,"speechTracks":1,
        "dryDialogueStereoFloatSha256":hashlib.sha256(raw[:frames*8]).hexdigest(),
        "musicRmsDbRelativeToSpeech":db(math.sqrt(bed_energy/frames)/speech_rms),
        "effectPeakDbFS":db(effect_peak*gain),"dialogueGainDb":db(gain)}
