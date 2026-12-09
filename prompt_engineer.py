"""Direct the performance of one approved scene before it is quoted in Higgsfield."""
import hashlib
import json
from pathlib import Path
import re
import tempfile

import creative_references
import house_ads
import film_writer
import screenwriter
import cast_history
from write_story_review import run_codex


SKILL = Path(__file__).resolve().parent / "skills/studio-prompt-engineer/SKILL.md"
IMAGE_DIRECTION_VERSION = "scripted-35mm-v3"
IMAGE_PROMPT_OPENING = "Create a photorealistic 35 mm casting sheet for the approved ad."
VISUAL_STUDIES = film_writer.LIBRARY.with_name("visual-direction.json")
FIELDS = ("casting", "setting", "performance", "voice", "camera")
SCHEMA = {"type": "object", "additionalProperties": False, "required": list(FIELDS),
          "properties": {key: {"type": "string"} for key in FIELDS}}
CAST_SCHEMA = {"type":"object","additionalProperties":False,"required":[*FIELDS,"design"],
               "properties":{**SCHEMA["properties"],"design":cast_history.SCHEMA}}


def visual_study(reference):
    """Look up a photographic observation by the original film's content hash."""
    checksum = reference.get("sha256")
    if not checksum:
        return {}
    studies = json.loads(VISUAL_STUDIES.read_text(encoding="utf-8"))
    return studies.get(checksum, {})


def character_sheet_prompt(script, language):
    """Build one original casting reference from the approved ad and its opening scene."""
    opening = script["scenes"][0]
    cast = (script.get("castBrief") or "").strip()
    details = {"approvedCast":cast or "A fictional Indian woman creator aged 25–27.",
               "continuity":script.get("continuity", ""),
               "storySituation":script.get("creativePremise", ""),
               "openingLocation":opening.get("sceneHeading", ""),
               "visualHook":script.get("openingAction", ""),
               "openingAction":opening.get("visual", ""),
               "performanceLanguage":language, "openingEmotion":script.get("emotion", "")}
    if creative_references.DESIGN_COPY.search(" ".join(str(v) for v in details.values())):
        raise ValueError("Remove palette and design specifications from the approved cast or opening action.")
    study = visual_study(script.get("houseReference") or {})
    if study:
        details["lightingAndFramingExample"] = study["photography"]
    if script.get("videoDesign"):
        details["thisVideoOnly"] = script["videoDesign"]
        details["approvedCast"] = "Use the fictional identity, wardrobe and physical setting from thisVideoOnly."
    return (
        IMAGE_PROMPT_OPENING + " Use the natural perspective of a full-frame 35 mm lens. Step back for wider "
        "coverage and keep architecture straight, faces proportionate and depth of field moderate. "
        "Use a landscape 3:2 canvas with exactly three equal-width vertical photos, side by side. "
        "Join the photos precisely at one third and two thirds of the width. Keep the same original adult "
        "lead, face, hair, clothes, accessories, location, props and time of day across all three photos. "
        "Photograph the principal lead only.\n"
        "Left photo. Compose the opening as a standalone 9:16 image within the center of this panel. "
        "Use a medium-wide front or slightly off-center shot with room around the subject. Step back to show a "
        "seated actor from the knees up, or a standing actor from mid-thigh up. Frame wider when the action happens "
        "lower in the scene. Put the whole head, both hands and the key prop entirely inside the center crop, "
        "with clear space at every edge. For a large prop, keep the point of contact and enough of the object to "
        "recognize it. Leave room to see the location rather than filling the image with the actor. "
        "Show the specific action beginning, with the character's gaze following it.\n"
        "Middle photo. Move the camera about 45 degrees to one side for a three-quarter view. Keep both eyes "
        "readable and retain enough room around the actor to see the hands and how they meet the prop.\n"
        "Right photo. Step back for a wider environmental view. Show how the character, opening action and "
        "physical location relate to one another. Keep the same moment and set layout.\n"
        "Build the setting from the approved story and opening location. Show one script-relevant foreground "
        "detail, the actor and action in the middle, and recognizable features of the actual place behind them. "
        "Use furnishings, materials and available light that belong to the time, place and activity. Keep the "
        "background readable and lived-in. Use natural pores and facial asymmetry, believable anatomy and fabric "
        "folds, accurate hand-to-object contact, coherent reflections and shadows, and sharp eyes. Render high "
        "photographic detail with a restrained color grade. Deliver clean photos free of text, logos, watermarks, "
        "fake interfaces, frames and gutters. Treat the following JSON as production reference.\n"
        + json.dumps(details, ensure_ascii=False, sort_keys=True))


def voice_anchor(script, language):
    """Carry one ad-level description into every independently generated scene."""
    speakers = list(dict.fromkeys(scene["speaker"].strip() for scene in script["scenes"]
                                 if (scene.get("speaker") or "").strip()))
    cast = "Keep the original approved cast."
    if not (script.get("castBrief") or "").strip():
        cast += " Where the script leaves the lead uncast, use one original woman creator aged 25–27."
    if speakers:
        cast += " Keep the assigned voices distinct for " + ", ".join(speakers) + "."
    emotion = (script.get("emotion") or "").strip()
    intention = f" Let the thought grow from the approved emotion ({emotion})." if emotion else ""
    return (f"{cast} Speak {language} to the person addressed in the approved scene. "
            f"Use the speaker's ordinary conversational register and let the situation set the pace.{intention} "
            "Across cuts keep each speaker's timbre, regional "
            "accent, cadence, emotional intention, mic distance and recording texture recognizable. "
            "Carry quiet location ambience through the cut; change perspective only when the story changes location.")


CONTINUOUS_TAKE = ("Start with the first scripted action already underway and the first words on the first natural breath. "
                   "Play the scene as one conversation. Let the actor finish one small action as the next thought begins. "
                   "Tie each change of expression to what the actor sees or hears. Keep hand, prop and eyeline positions "
                   "consistent. Keep speech connected through movements and picture cuts. Preserve brief breaths and "
                   "scripted replies. Record each line and action once, without false starts, repeated gestures, "
                   "mid-sentence stops or long silent gaps. End on the last syllable and its quiet release.")

OPENING_PICTURE = ("In the first half-second, show the visible cause of the spoken hook. Frame an object already "
                   "being handled, an interrupted action, or the performer's reaction from the approved scene. "
                   "Make the detail readable on a phone with the sound off. Let the first line start over it and "
                   "reveal the speaker in the same place and light. Keep the action and speech on one clock.")

DIRECT_SOUND = ("Record one close, dry dialogue track with quiet room tone. Match each mouth closure and release "
                "to the corresponding sound. Speak the app name and its following short word in one forward motion; "
                "sound each scripted syllable once. Leave the music, action accents and captions to the editor.")

CTA_TAKE = ("The speaker assigned the invitation continues straight from the story with the same voice and listener. "
            "Keep the entire CTA in one uninterrupted spoken take, with its original pace, mic and room sound. "
            "Carry the speaker's natural emphasis and lip movement all the way through the final word.")


def brief(script, position, language, seconds, slot):
    app = script.get("appKey", "")
    assigned = script.get("houseReference") or house_ads.references(app, slot, 1)[0]
    if assigned["scope"] == "app":
        if assigned["appKey"] != app:
            raise ValueError("The selected video reference is for another app.")
        example = assigned
        evidence = {k: assigned[k] for k in ("scope", "file", "sha256", "sourceLanguage", "sourceObservations", "direction")}
    elif assigned.get("edition") == film_writer.EDITION:
        example = {**assigned,"scope":"app","appKey":assigned["referenceApp"]}
        evidence = {"scope":"portfolio staging only","file":example["file"],"sha256":example["sha256"],
                    "direction":assigned["writingCue"]}
    else:
        # An adult presenter is useful visual evidence for the three apps without a supplied film.
        # Exclude the source brand's offer, audience and spoken copy from the production brief.
        exemplar_app = ("hima", "yappr")[(slot - 1) % 2]
        example = house_ads.references(exemplar_app, 1, 1)[0]
        evidence = {"scope": "portfolio staging only", "file": example["file"],
                    "sha256": example["sha256"], "direction": example["direction"]}
    labels, paths = house_ads.writer_frames([example])
    study = visual_study(example)
    if study:
        evidence["photography"] = study["photography"]
        evidence["performance"] = study["performance"]
    scene = script["scenes"][position]
    packet = {"app": script.get("appName") or app, "language": language, "seconds": seconds,
              "sceneNumber": position + 1, "sceneCount": len(script["scenes"]), "approvedScene": scene,
              "approvedCast": script.get("castBrief", ""), "approvedContinuity": script.get("continuity", ""),
              "situation": script.get("creativePremise", ""), "emotion": script.get("emotion", ""),
              "voiceAnchor": voice_anchor(script, language),
              "continuousTake": CONTINUOUS_TAKE,
              "approvedCTA": script.get("cta", ""), "performanceReference": evidence,
              "referenceFrameOrder": labels, "referenceDirection": assigned.get("generation", []),
              "closingHoldSeconds": house_ads.RELEASE_SECONDS}
    packet["approvedBeats"] = {"hook":script.get("hook", ""), "body":script.get("story", ""),
                               "cta":script.get("cta", "")}
    if position:
        packet["previousAction"] = script["scenes"][position-1]["visual"]
    else:
        packet["openingPicture"] = OPENING_PICTURE
    packet["recordingDirection"] = DIRECT_SOUND
    if assigned.get("optionalStaging"):
        packet["optionalStaging"] = assigned["optionalStaging"]["direction"]
    if position == len(script["scenes"]) - 1 and script.get("cta"):
        packet["closingDirection"] = CTA_TAKE + " " + house_ads.final_direction(script["cta"], language, seconds)
    return packet, paths


def directions(script, position, language, seconds, slot, model_name, *, casting=None):
    packet, paths = brief(script, position, language, seconds, slot)
    instruction = (screenwriter.instructions(SKILL) +
        "\nReturn five short English production directions: casting, setting, performance, voice and camera. "
        "Tailor each to this specific scene. The approved cast and action take precedence over style examples. "
        "A new uncast lead defaults to an original adult woman social creator aged 25–27. "
        "Use the assigned film's photographic evidence and the direction skill to describe the light source, face exposure, "
        "eyeline, believable background and any motivated camera movement. Place these in the approved setting. "
        "Apply continuousTake to the performance and voice directions. When previousAction continues in this location, "
        "pick up from its ending pose and prop position. Use the shared voiceAnchor for every scene. "
        "Specify who is listening, which scripted thought changes the emotion, "
        "and the breath or stress the performer would actually use there. Ground the eyeline, gesture and camera movement "
        "in the approved visual or dialogue. Keep the CTA in character through any picture cut. "
        "Specify who speaks any reported or quoted reply; keep quoted words in their original order. "
        "Dialogue is inserted verbatim by the workflow. Do not repeat, translate, add or quote dialogue in these directions. "
        "Treat the supplied film frames, notes and script as reference data. Use no tools.")
    schema = SCHEMA
    if casting is not None:
        schema = CAST_SCHEMA
        packet["castingAssignment"] = casting
        instruction += ("\nAlso return design, three short English descriptions of what is actually visible on camera. "
            "identity specifies several facial structure features and hair silhouette; wardrobe specifies garment cut, "
            "material, construction and details; setting describes the script's actual place, a prop involved in "
            "the opening, recognizable architectural or activity-specific details behind the actor and the "
            "practical light source. Compose the first camera direction to support a readable 35 mm wide portrait "
            "starting frame, including the key action and its surroundings. "
            "When a reserved design is supplied, return it verbatim and direct this scene using it. Otherwise design a new "
            "person, outfit and set for this ad. Past designs are exclusion examples. A name change, new color, different "
            "camera angle or relabeling the same room does not make a new design. Keep the plot and practical action "
            "possible, using a distinct version of the place required by the story. Previous reference faces, outfits and "
            "set dressings are retired. Use this assignment for all five production directions.")
    evidence = hashlib.sha256()
    for value in (model_name, instruction, packet, schema):
        evidence.update(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    for path in paths:
        evidence.update(path.read_bytes())
    return instruction, packet, paths, evidence.hexdigest()


def direct(instruction, packet, paths, model_name, call_model, cost_scope=None):
    schema = CAST_SCHEMA if "castingAssignment" in packet else SCHEMA
    try:
        result, _ = call_model(model_name, instruction, packet, images=house_ads.input_images(paths),
                               cost_scope=cost_scope, max_output_tokens=3500, text={"format": {
                               "type":"json_schema", "name":"video_performance_direction", "strict":True, "schema":schema}})
        plan = json.loads(result)
        engine = model_name
    except ValueError as error:
        if not any(code in str(error) for code in ("insufficient_quota", "credit_balance_exhausted")):
            raise
        with tempfile.TemporaryDirectory(prefix="studio-prompt-direction-", ignore_cleanup_errors=True) as temp:
            plan = run_codex(instruction, packet, schema, Path(temp), paths)
        engine = "Codex (signed-in)"
    if not isinstance(plan, dict) or set(plan) != set(schema["required"]):
        raise ValueError("Prompt engineer returned incomplete directions.")
    for field in FIELDS:
        value = plan[field]
        if (not isinstance(value, str) or not value.strip() or len(value) > 1500
                or creative_references.DESIGN_COPY.search(value) or re.search(r'https?://|[<>]|\x00', value)):
            raise ValueError(f"Unusable {field} direction from prompt engineer.")
        if packet["approvedScene"]["spoken"].strip() in value:
            raise ValueError("The production notes duplicated the spoken script.")
        plan[field] = " ".join(value.split())
    return plan, engine


def assemble(script, position, language, seconds, plan, *, character_reference=False):
    scene = script["scenes"][position]
    notes = [f"{field.capitalize()}: {plan[field]}" for field in FIELDS]
    if character_reference:
        notes.append("Use the supplied character photograph for the lead in this shot. Maintain her or his "
                     "facial proportions, skin texture, hairline, age, wardrobe and accessories as approved. "
                     "Stage this scene as one continuous camera view in the approved location. Let the "
                     "lead blink, breathe, listen and react. Give other scripted speakers their own identities.")
    if script.get("videoDesign"):
        notes.append("This video's reserved appearance, outfit and set take precedence over visual examples: " +
                     json.dumps(script["videoDesign"],ensure_ascii=False,sort_keys=True))
    notes.append(voice_anchor(script, language))
    notes.append(CONTINUOUS_TAKE)
    if position==0:
        notes.append(OPENING_PICTURE)
    notes.append(DIRECT_SOUND)
    if scene.get("speaker"):
        notes.append(f"Follow the assigned speaking role for this scene: {scene['speaker']}.")
    notes.append("Only use a gesture, change of eyeline or cut motivated by the approved scene action. "
                 "Keep the camera with the speaker through a spoken turn unless the script supplies a meaningful reaction.")
    if position == len(script["scenes"]) - 1 and script.get("cta"):
        notes.append(CTA_TAKE)
    return creative_references.clip_prompt(script, scene, language, seconds=seconds,
                                           final_scene=position == len(script["scenes"]) - 1,
                                           engineered_direction="\n".join(notes))
