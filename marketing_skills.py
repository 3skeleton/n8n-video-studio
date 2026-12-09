"""Use the relevant sections of the pinned Marketing Skills collection at each stage."""
from functools import lru_cache
from pathlib import Path
import re

REVISION="68882ca594fc09dccb6385118df4b06ded66a26e"
ROOT=Path(__file__).with_name("marketing-skills")
STAGES={
    "research":{"customer-research":["Mode 1: Analyzing Existing Research Assets"],"competitor-profiling":["Core Principles"]},
    "writing":{"ad-creative":["Grounded Inputs","Generating Ad Copy","Writing Quality Standards"],"copywriting":["Copywriting Principles","Voice and Tone"]},
}

@lru_cache(maxsize=2)
def guidance(stage):
    result=[]
    for name,headings in STAGES[stage].items():
        parts=re.split(r"^## (.+?)\s*$",(ROOT/name/"SKILL.md").read_text(encoding="utf-8"),flags=re.M)
        sections=dict(zip(parts[1::2],parts[2::2]))
        result.extend(name+" / "+h+"\n"+sections[h].strip() for h in headings)
    return "\n\n".join(result)
