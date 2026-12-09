# Submission inventory

Upload only the contents of this folder. The workspace and the existing `n8n-video-studio` directory are the working originals. Neither was a Git repository when inspected. This folder has an allowlist-style `.gitignore`; paths outside the list below are excluded, including any private files supplied locally for a run.

## Ready to include

```text
.env.example
.gitignore
README.md
SUBMISSION.md
brief.example.json
cast_history.py
casting_review.py
character_sheet.py
competitive_ads.py
cost-workbook.example.json
creative_references.py
cta_guidance.py
editor.py
english_subtitles.py
examples/cost-headers.tsv
examples/preview.json
feature_ads.py
film_writer.py
fonts/NotoSansDevanagari-OFL.txt
fonts/NotoSansDevanagari.ttf
fonts/NotoSansKannada-OFL.txt
fonts/NotoSansKannada.ttf
fonts/NotoSansMalayalam-OFL.txt
fonts/NotoSansMalayalam.ttf
fonts/NotoSansTamil.ttf
fonts/NotoSansTelugu-OFL.txt
fonts/NotoSansTelugu.ttf
fonts/OFL.txt
house_ads.py
manual_test.py
marketing-skills/LICENSE
marketing-skills/ad-creative/SKILL.md
marketing-skills/ad-creative/references/hook-system.md
marketing-skills/competitor-profiling/SKILL.md
marketing-skills/copywriting/SKILL.md
marketing-skills/customer-research/SKILL.md
marketing_skills.py
ops/character_workflow.py
ops/test_cast_history.py
package-lock.json
package.json
particle_review.py
performance_edit.py
performance_sound.py
prompt_engineer.py
requirements.txt
roman_subtitles.py
screenwriter.py
script_novelty.py
script_sheet.py
script_sync.py
skills/studio-prompt-engineer/SKILL.md
skills/studio-screenwriter/SKILL.md
start-worker.ps1
studio-pipeline.json
studio.py
tests/test_script_novelty.py
video_costs.py
video_drive.py
write_story_review.py
```

The export includes the complete 141-node graph. The submission copy removes 44 saved node credential references and its instance-specific workflow ID, clears the initial run choice to `preview`, and disables both schedule triggers. The saved workspace export had no pinned data.

## Excluded

| Paths or file types | Reason |
| --- | --- |
| Workspace `.env.local`, any real `.env*`, credential or OAuth exports, cookie and token files, API key files, and n8n databases or volumes | Credentials or machine-specific state. Only the placeholder `.env.example` is included. |
| Original `n8n-video-studio/studio-pipeline.json`, `brief.json`, and `cost-workbook.json` | Originals retain local workflow identity, credential bindings, private accounts, workbook identifiers or business settings. Use the sanitized graph and example configs above. |
| Original `n8n-video-studio/README.md` | Contains live workbook and local workflow references. The submission has a standalone README. |
| `n8n-video-studio/references/**`, `n8n-video-studio/skills/ad-analyzer/**` and `n8n-video-studio/samples/**` | Supplied research, campaign materials, private ads and excerpts, source frames, custom watchlists, or a third-party adaptation. The inputs needed at runtime are listed below. |
| `n8n-video-studio/deliveries/**`, SQLite files and sidecars, log files, and provider receipts | Historical scripts, cost data, signed URLs, Google Drive IDs, media, and local job state. |
| Original media files and archives, including MP4, MOV, WAV, ZIP, and Whisper model weights | Large or private assets. The workspace scan found 33 media, model, or archive files at least 50 MiB. The largest was about 1.51 GiB. |
| `.tools/**`, `.tool-cache/**`, virtual environments, `node_modules/**`, and Python caches | Reproducible dependencies, binaries, and local caches. The included Noto fonts retain their OFL notices. |
| Workspace `tmp/**`, `output/**`, `outputs/**`, edit directories, sibling projects, and any other path absent from the allowlist | Local work outside the submission. Unused material from the vendored marketing skills is also excluded. |

## Private inputs for live production

Use this list to provision a clone over an approved channel. Keep the original paths relative to the Studio directory, including the dated edition directories. Avoid pointing a fresh clone at the existing production queue or workbooks until you intend to operate on them.

| Local path | Used for |
| --- | --- |
| `brief.json` and `cost-workbook.json` | Your active app brief, Google account and workbook IDs. Start from the included examples or create local copies from approved originals. |
| `references/2026-12-04/catalog.json` | Brand and competitor briefs. Keep the referenced assets at the catalog's paths. |
| `references/2026-12-04/campaign-features.json`, `Innovfix-performance-marketing-guide-2026-12-04.pdf`, and `Innovfix-Meta-ad-by-ad-production-guide-2026-12-04.pdf` in the same directory | Required if using the campaign PDF helper and original app campaigns. PDF names come from the feature catalog. |
| `references/2026-12-04/icons/**` and `references/2026-12-04/end-cards/**` | Catalog-linked artwork for the alternate editing path. |
| `references/2026-12-07-source-films/films.json`, `visual-direction.json`, and `frames/*.jpg` in the same directory | The active writer library and checksum-keyed shot reference frames. Supply the approved copies together. Full reference-film MP4s are unnecessary for these reads. |
| `references/house-ads/shared.json`, `hima.json`, `yappr.json`, `mixmatch.json`, and their `frames/*.jpg` | Older and fallback creative-reference paths. Supply the applicable views for any retained legacy scripts. |
| `references/cta-playbook.json` | Approved app and language call-to-action wording. |
| `skills/ad-analyzer/SKILL.md`, `skills/ad-analyzer/references/innovfix-competitors.json`, and its referenced evidence CSV | Studio research guidance and the competitor watchlist. The competitive ads extractor in the editing user's local Codex skill directory is optional. |
| `../.tools/whisper/Release/` and `../.tools/whisper/ggml-large-v3-turbo.bin` | External Whisper binary, its DLLs, and model weights. See the README for setup. |

## Before approving upload

1. Review the exact file list above and confirm the destination account or organization, repository name, **Private** visibility, and allowed collaborators.
2. Decide who can receive the private production inputs. Verify that the demo recording and sample video links work for the intended reviewers. Keep Drive sharing limited to those reviewers.
3. Replace the two Drive placeholders only with approved links. A demo recording should avoid showing credential fields, private sheet rows, or provider account details.
4. Rotate any provider credential previously shared in chat. Connect replacement credentials inside n8n or through the local worker environment.
5. Confirm the intended n8n export matches the workflow on your PC once Docker is available. Import into a separate inactive workflow and verify the preview before authorizing a paid test.

The Google Drive demo links remain placeholders. This preparation made no paid requests and performed no GitHub operations.

