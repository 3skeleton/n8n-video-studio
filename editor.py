"""Assemble Higgsfield scene files on a HeyGen HyperFrames timeline."""
import json
from html import escape
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import urllib.request
from urllib.parse import urlsplit

import creative_references

ROOT = Path(__file__).resolve().parent
CLI = ROOT / "node_modules/hyperframes/bin/hyperframes.mjs"

def media_url(url):
    host = (urlsplit(url).hostname or "").lower()
    if urlsplit(url).scheme != "https" or not any(host==s or host.endswith("."+s) for s in ("higgsfield.ai","higgs.ai","cloudfront.net","higgsfield.io","fal.media")):
        raise ValueError("Unexpected media host. Check the returned Higgsfield clip URL.")
    return url

class MediaRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req,fp,code,msg,headers,media_url(newurl))

def download(url, path):
    if path.is_file(): return
    path.parent.mkdir(parents=True,exist_ok=True)
    part=path.with_suffix(".download")
    with urllib.request.build_opener(MediaRedirect()).open(media_url(url),timeout=90) as stream, part.open("wb") as out:
        received=0
        while block:=stream.read(1024*1024):
            received+=len(block)
            if received>512*1024*1024: raise ValueError("Scene exceeds 512 MB.")
            out.write(block)
    inspect_media(part)
    part.replace(path)

def inspect_media(path):
    info=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(path)],timeout=30))
    kinds={s.get("codec_type") for s in info["streams"]}
    if "video" not in kinds or "audio" not in kinds:
        raise ValueError("Expected a video clip with native narration.")
    length=float(info["format"]["duration"])
    if not 0<length<3600: raise ValueError("Invalid clip duration")
    return length

def hyper(cwd,*args):
    command=["node",str(CLI),*map(str,args)]
    env={**os.environ,"HYPERFRAMES_NO_TELEMETRY":"1","HYPERFRAMES_SKIP_SKILLS":"1"}
    result=subprocess.run(command,cwd=cwd,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                          text=True,encoding="utf-8",errors="replace",timeout=1100)
    if result.returncode:
        raise RuntimeError("HyperFrames "+args[0]+" failed. "+result.stdout[-1100:])

def end_card_clip(card, project, duration):
    asset = card["asset"]
    name = "brand-card" + asset.suffix
    shutil.copyfile(asset, project/name)
    length = min(2.0, duration)
    timing = f'id="brand-ending" class="clip" data-start="{duration-length:.6f}" data-duration="{length:.6f}" data-track-index="2"'
    frame = "position:absolute;inset:0;width:100%;height:100%;z-index:2"
    if "action" not in card:
        return f'<img {timing} src="{name}" alt="" style="{frame};object-fit:contain;background:#000">'
    ground, ink, accent = card["colors"]
    language = card.get("language", "Tamil")
    lang_code = creative_references.LANGUAGES[language.strip().casefold()][0]
    shutil.copyfile(creative_references.caption_font(language), project/"card-font.ttf")
    return ('<style>@font-face{font-family:StudioCard;src:url("card-font.ttf") format("truetype");font-weight:100 900}</style>'
            f'<div {timing} lang="{lang_code}" style="{frame};background:{ground};color:{ink};text-align:center;'
            'font-family:StudioCard,sans-serif;display:flex;flex-direction:column;align-items:center;'
            'justify-content:center;box-sizing:border-box;padding:14% 6% 35%">'
            f'<img src="{name}" alt="" style="width:22%;height:auto;margin-bottom:6%">'
            f'<strong style="font-size:5.8vw">{escape(card["name"])}</strong>'
            f'<span style="font-size:4.6vw;color:{accent}">{escape(card["action"])}</span></div>')


def render_video(folder, count, card=None):
    final=folder/"final.mp4"
    if final.is_file():
        inspect_media(final)
        return final
    clips=[folder/f"scene-{n+1}.mp4" for n in range(count)]
    lengths=[inspect_media(p) for p in clips]
    with tempfile.TemporaryDirectory(prefix="hyperframes-",dir=folder) as tmp:
        staging=Path(tmp); project=staging/"edit"
        hyper(staging,"init","edit","--video",clips[0].resolve(),"--keep-original","--skip-transcribe","--skip-skills","--non-interactive")
        template=project/"index.html"
        html=template.read_text(encoding="utf-8")
        source=re.search(r"<video\b[^>]*\bid=\"a-roll\"[^>]*>\s*</video>",html,re.S)
        if not source: raise RuntimeError("HyperFrames base video template has changed.")
        timeline=[]
        start=0.0
        for n,(src,length) in enumerate(zip(clips,lengths),1):
            name=src.name
            if not (project/name).exists(): shutil.copyfile(src,project/name)
            vid=source.group().replace('id="a-roll"',f'id="shot-{n}" muted')
            for key,value in (("src",name),("data-start",f"{start:.6f}"),("data-duration",f"{length:.6f}")):
                vid=re.sub(fr'(?<![\w-]){key}="[^"]*"',f'{key}="{value}"',vid)
            vid=vid.replace('data-has-audio="true"','data-has-audio="false"')
            timeline.extend([vid,f'<audio id="voice-{n}" class="clip" src="{name}" data-start="{start:.6f}" data-duration="{length:.6f}" data-track-index="1" data-volume="1"></audio>'])
            start+=length
        if card:
            timeline.append(end_card_clip(card,project,start))
        html=html[:source.start()]+"\n".join(timeline)+html[source.end():]
        html=re.sub(r'(id="root"[^>]*?data-duration=")[^"]+',lambda m:m[1]+f"{start:.6f}",html,count=1,flags=re.S)
        html=re.sub(r'https://cdn\.jsdelivr\.net/npm/gsap@[^"]+/dist/gsap\.min\.js','gsap.min.js',html)
        shutil.copyfile(ROOT/"node_modules/gsap/dist/gsap.min.js",project/"gsap.min.js")
        template.write_text(html,encoding="utf-8")
        hyper(project,"lint")
        hyper(project,"inspect","--samples","3")
        target=staging/"complete.mp4"
        hyper(project,"render","--fps","30","--output",target)
        actual=inspect_media(target)
        if abs(actual-start)>0.4: raise ValueError("Rendered duration does not match the scene timeline.")
        target.replace(final)
    return final
