"""Direct the performance of one approved scene before it is quoted in Higgsfield."""
from datetime import date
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
IMAGE_DIRECTION_VERSION = "natural-portrait-v9"
IMAGE_PROMPT_OPENING = "Create a photorealistic 35 mm casting sheet for the approved ad."
IMAGE_REFERENCE_MARKER = "\nFirst-frame reference JSON:\n"
DEFAULT_CAST = "An original fictional adult Indian woman aged 25–27. Rotate casting across India independently of the spoken language."
WARDROBE_STYLES = (
    "a women's fitted Western knit top with high-waisted jeans",
    "a fitted women’s scoop-neck cotton top and straight-leg denim jeans",
    "a Western day dress with an easy A-line silhouette",
    "a women's wrap blouse with tailored casual trousers",
    "a women's short-sleeve Western top with an A-line midi skirt",
    "a contemporary women's kurta set with a coordinated dupatta",
)
PORTRAIT_REALISM = (
    "Photograph a candid moment. Keep her natural complexion, fine skin texture, slight facial asymmetry, "
    "soft under-eye contours, individual brow hairs and a few flyaways. Both eyes focus on the same subject, "
    "with relaxed eyelids, natural off-white sclera and small catchlights consistent with the light source. "
    "Keep the jaw loose and lips softly at rest or just parting to speak. Let a smile reach the eyes only "
    "when the scene motivates one. Use subtle everyday makeup. Avoid drawn brows, a pinched grin, "
    "painted lashes, waxy skin, artificial pore patterns and beauty filters."
)
PORTRAIT_STYLING = (
    "Give the lead a flattering, camera-ready everyday look with neatly styled hair, subtle grooming and a natural expression. "
    "Use the approved wardrobe across all views. For unspecified details, use women's garment cuts, fit and proportions "
    "that suit the activity, including Western tops and jeans, day dresses, wrap blouses or an Indian outfit that fits the scene."
)
FIRST_FRAME_RULES = (
    "Describe one photograph in English, at the earliest readable moment of the scripted opening action. "
    "If a prop, light or environment changes as the hook happens, describe the state just after that change. "
    "State which practical lights are lit or dark and what visible surface shows their light if that is the hook. "
    "For example, if a power cut makes the lead switch on a torch, the ceiling fixture is visibly dark, "
    "the torch is on, and a distinct pool of light falls on the table. Keep the face readable with plausible ambient fill. "
    "Choose the camera angle that actually reveals the evidence. For a reflection, show the reflective face of the mirror "
    "and the matching reflection. For a hand hovering, leave a visible air gap. For task light, name both the light source "
    "and the exact surface where its patch must read. Bring the whole hand, prop and any essential fixture comfortably "
    "inside the portrait crop. Exclude later events, lighting changes, screen inserts, dialogue and type."
)
PHONE_DIRECTION = (
    "Keep phone screens dark, face down, or turned away from camera for the entire scene. Show phone use through "
    "the performer's actions and expressions. Keep the frame free of readable phone interfaces, gameplay and screen cutaways."
)
VISUAL_STUDIES = film_writer.LIBRARY.with_name("visual-direction.json")
FIELDS = ("casting", "setting", "performance", "voice", "camera")
SCHEMA = {"type": "object", "additionalProperties": False, "required": list(FIELDS),
          "properties": {key: {"type": "string"} for key in FIELDS}}
CAST_SCHEMA = {"type":"object","additionalProperties":False,"required":[*FIELDS,"design","openingFrame"],
               "properties":{**SCHEMA["properties"],"design":cast_history.SCHEMA,"openingFrame":{"type":"string"}}}


def visual_study(reference):
    """Look up a photographic observation by the original film's content hash."""
    checksum = reference.get("sha256")
    if not checksum:
        return {}
    studies = json.loads(VISUAL_STUDIES.read_text(encoding="utf-8"))
    return studies.get(checksum, {})


def production_options(cfg, app):
    """Freeze new scripts' visual settings without changing previously approved jobs."""
    portrait = app.get("creatorPortrait", cfg.get("creatorPortrait", app["key"] == "hima"))
    subtitles = app.get("subtitles", cfg.get("subtitles", app["key"] != "hima"))
    if type(portrait) is not bool or type(subtitles) is not bool:
        raise ValueError("Use JSON booleans for creatorPortrait and subtitles.")
    options = {"creatorPortrait": portrait, "subtitles": subtitles}
    if portrait:
        framing = app.get("creatorFraming", cfg.get("creatorFraming", "waist-up"))
        if framing not in ("waist-up", "full-body"):
            raise ValueError("Choose waist-up or full-body for creatorFraming.")
        options["creatorFraming"] = framing
    if "videoResolution" in cfg:
        options["videoResolution"] = cfg["videoResolution"]
    return options


def camera_direction(script):
    if not script.get("creatorPortrait", script.get("appKey") == "hima"):
        return "Compose a readable 35 mm wide portrait within the opening panel of the three-view sheet. "
    if script.get("creatorFraming") == "full-body":
        return ("Full-length head-to-toe portrait, whole adult figure occupying about 80 percent of frame height. "
                "Leave air above the hair and floor below both shoes. Keep both hands in frame. "
                "Use a level mid-torso-height camera with a natural 40 mm perspective several metres back. "
                "Keep the face sharply resolved at this distance and let the feet carry the weight naturally. ")
    return ("Eye-level camera on stable support, waist up, face large and in focus. "
            "Keep the working hands fully inside the lower frame. ")


def character_sheet_prompt(script, language, opening_frame=None):
    """Build one original casting reference from the approved ad and its opening scene."""
    opening = script["scenes"][0]
    cast = (script.get("castBrief") or "").strip()
    if not opening_frame:
        opening_frame = script.get("openingAction") or opening["visual"].split(". ",1)[0]
    details = {"approvedCast":cast or DEFAULT_CAST,
               "openingLocation":opening.get("sceneHeading", ""),
               "approvedFirstFrame":opening_frame,
               "performanceLanguage":language}
    if creative_references.DESIGN_COPY.search(" ".join(str(v) for v in details.values())):
        raise ValueError("Remove palette and design specifications from the approved cast or opening action.")
    if script.get("creatorPortrait", script.get("appKey") == "hima"):
        details["thisVideoOnly"]=script.get("videoDesign",{})
        if details["thisVideoOnly"]:
            details["approvedCast"] = "Follow the reserved fictional identity, clothing and location in thisVideoOnly."
        return ("Single 9:16 creator portrait. One full bleed unretouched photograph, one adult woman in one room. "
                + camera_direction(script) + PORTRAIT_REALISM + " "
                "Follow approvedFirstFrame for the action, eyeline, setting and practical light. When speaking "
                "directly to the viewer, look into the lens. Keep fingers relaxed with real joints and contact. "
                "Use soft indirect daylight when appropriate, gentle fill, natural shadows and neutral white balance. "
                "Resolve eyes, hairline, fingertips, fabric folds and lived-in details without oversharpening. "
                "No collage, screen, letters, beauty filter, artificial pore pattern, glossy skin, glow, glare, haze, grain, "
                "blur, flare, vignetting or HDR sharpening." + IMAGE_REFERENCE_MARKER + json.dumps(details,ensure_ascii=False))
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
        "Photograph the principal lead only. All three photographs freeze the exact same opening instant. "
        "Follow approvedFirstFrame for the state of the room, hands, key prop and practical light, including "
        "which fixtures are off and where any active lamp or torch visibly falls. Use the appearance and "
        "layout of the approved cast and set. The frame's practical lighting takes precedence over reference lighting. "
        + PORTRAIT_REALISM + " " + PORTRAIT_STYLING + " "
        "Keep enough practical ambient fill for a readable face, without erasing the light contrast of the hook.\n"
        "Left photo. Compose the opening as a standalone 9:16 image within the center of this panel. "
        "Use the camera angle in approvedFirstFrame with room around the subject. Use a medium-wide view, stepping back to show a "
        "seated actor from the knees up, or a standing actor from mid-thigh up. Frame wider when the action happens "
        "lower in the scene. Put the whole head, both hands, key prop and any necessary practical light inside the crop. "
        "Keep them at least 12 percent of the photo width from either vertical panel border and leave room above fixtures. "
        "For a large prop, keep the point of contact and enough of the object to "
        "recognize it. Leave room to see the location rather than filling the image with the actor. "
        "Show the specific action beginning, with the character's gaze following it.\n"
        "Middle photo. Move the camera about 45 degrees to one side for a three-quarter view. Keep both eyes "
        "readable and retain enough room around the actor to see the hands and how they meet the prop.\n"
        "Right photo. Step back for a wider environmental view. Show how the character, opening action and "
        "physical location relate to one another. Keep the same moment and set layout.\n"
        "Build the setting from the approved story and opening location. Show one script-relevant foreground "
        "detail, the actor and action in the middle, and recognizable features of the actual place behind them. "
        "Use furnishings, materials and available light that belong to the time, place and activity. Keep the "
        "background readable and lived-in. Use clear healthy skin in her natural complexion, subtle texture and facial asymmetry, believable anatomy and fabric "
        "folds, accurate hand-to-object contact, coherent reflections and shadows, and sharp eyes. Render high "
        "photographic detail with a restrained color grade. Deliver clean photos free of text, logos, watermarks, "
        "fake interfaces, frames and gutters. " + PHONE_DIRECTION + " Treat the following JSON as first-frame reference."
        + IMAGE_REFERENCE_MARKER
        + json.dumps(details, ensure_ascii=False, sort_keys=True))


def image_prompt_first_frame(prompt):
    """Read the first-frame contract stored with this exact image job."""
    _, marker, reference = prompt.partition(IMAGE_REFERENCE_MARKER)
    return json.loads(reference)["approvedFirstFrame"] if marker else None


def wardrobe_style(day, script_id):
    """Rotate style with the Studio date and reserved script number."""
    slot = int(script_id.rsplit("-",1)[-1])
    return WARDROBE_STYLES[(date.fromisoformat(day[:10]).toordinal()+slot-1) % len(WARDROBE_STYLES)]


def voice_anchor(script, language):
    """Carry one ad-level description into every independently generated scene."""
    speakers = list(dict.fromkeys(scene["speaker"].strip() for scene in script["scenes"]
                                 if (scene.get("speaker") or "").strip()))
    cast = "Keep the original approved cast."
    if not (script.get("castBrief") or "").strip():
        cast += " Where the script leaves the lead uncast, use " + DEFAULT_CAST[0].lower() + DEFAULT_CAST[1:]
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
        "Tailor each to this specific scene. The approved role and action take precedence over style examples. "
        "Default to " + DEFAULT_CAST[0].lower() + DEFAULT_CAST[1:] + " "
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
    instruction += " " + PHONE_DIRECTION
    schema = SCHEMA
    if casting is not None:
        schema = CAST_SCHEMA
        packet["castingAssignment"] = casting
        packet["firstSceneVisual"] = script["scenes"][0]["visual"]
        packet["visualHook"] = script.get("openingAction", "")
        instruction += ("\nAlso return design, three short English descriptions of what is actually visible on camera. "
            "identity specifies several facial structure features and hair silhouette; wardrobe specifies garment cut, "
            "material, construction and details; setting describes the script's actual place, a prop involved in "
            "the opening, recognizable architectural or activity-specific details behind the actor and the "
            "available practical fixtures. Put their exact opening light state in openingFrame. "
            + camera_direction(script) + PORTRAIT_REALISM + " "
            "Show the key action and its surroundings in the opening frame. "
            "When a reserved design is supplied, return it verbatim and direct this scene using it. Otherwise design a new "
            "person, outfit and set for this ad. For a new woman creator use a confident adult Indian lifestyle model aged 25–27 from any region of India, "
            "with a distinct face and hair silhouette. Across videos vary complexion, facial features and hairstyle "
            "naturally. Carry through a specific feminine outfit in approvedCast when it fits the action. Use the "
            "suggested wardrobeStyle to fill open details and choose one complete outfit with women's cuts and fit. "
            "Keep that outfit in every still and throughout the video. A costume needed for the story takes "
            "precedence over the rotation. Past designs are exclusion examples. A name change, new color, different "
            "camera angle or relabeling the same room does not make a new design. Keep the plot and practical action "
            "possible, using a distinct version of the place required by the story. Previous reference faces, outfits and "
            "set dressings are retired. Use this assignment for all five production directions. "
            "Also return openingFrame for the first scene of the ad, including when directing a later scene. "
            + FIRST_FRAME_RULES)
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
    for field in (*FIELDS, "openingFrame") if schema is CAST_SCHEMA else FIELDS:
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
                     "Match the reference complexion, eyelids, brow shape, jawline and mouth throughout speech. "
                     "Let the cheeks and lips move with the words. Keep gaze coordinated through natural blinks "
                     "without freezing the smile or changing facial geometry. Preserve the original light direction, gentle fill, "
                     "stable exposure and steady focus on eyes and hands. Preserve clear skin and fine hair detail. "
                     "No grain, artificial pores, beauty smoothing, glare, bloom, blur or sharpening halos. "
                     "Use small deliberate gestures with relaxed fingers close to the body. "
                     "Stage this scene as one continuous camera view in the approved location. Let the "
                     "lead blink, breathe, listen and react. Give other scripted speakers their own identities. "
                     + PHONE_DIRECTION)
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
