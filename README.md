# Video Studio

Video Studio turns an app brief into short, localized ads. One n8n workflow coordinates competitor research, script writing, Google Sheets verification, character image generation, video generation, editing, and delivery. A local Python worker manages the queue and editing state.

The worker develops an original hook, feature demonstration, and call to action from the brief and its reference material. The writer explains the feature through the dialogue and the creator's actions, with phone app interfaces kept off camera. The workflow verifies the script rows before requesting character images and video from Higgsfield. HyperFrames produces a portrait edit with optional word-timed Roman-script captions, music, sound effects, and a bottom-right AI disclosure. The delivery step uploads three aspect ratios to Google Drive and logs costs per video, keeping provider quotes and reported charges distinct.

## Demo and sample videos

- Demo recording in Google Drive — `<ADD_DEMO_RECORDING_GOOGLE_DRIVE_URL>`
- Sample videos in Google Drive — `<ADD_SAMPLE_VIDEOS_GOOGLE_DRIVE_FOLDER_URL>`

## Requirements

| Component | Requirement |
| --- | --- |
| Orchestrator | A local n8n instance with the HTTP Request, Code, and MCP Client nodes. The export targets Docker Desktop with the worker on the Windows host. Import was verified with n8n 3.4.3. [Workflow import](https://docs.n8n.io/build/manage-workflows/export-and-import.md) · [Docker Desktop networking](https://docs.docker.com/desktop/features/networking/networking-how-tos/) |
| Worker | Python 3.12 as the locally checked version, plus the dependencies in `requirements.txt`. The worker uses Python's SQLite library. |
| Renderer | Node.js 22.19 or newer for the pinned HyperFrames package, FFmpeg and FFprobe on PATH, and a Chromium browser available to HyperFrames. [HyperFrames CLI](https://github.com/heygen-com/hyperframes/blob/main/docs/developers/cli.mdx) |
| Transcription | Install the Windows whisper.cpp release and the `ggml-large-v3-turbo.bin` model. The worker expects `../.tools/whisper/Release/whisper-cli.exe`, its adjacent DLLs, and `../.tools/whisper/ggml-large-v3-turbo.bin` relative to the checkout. The Hindi speech check uses `ggml-small.bin` when available. [whisper.cpp and models](https://github.com/ggml-org/whisper.cpp) |
| Live providers | An OpenAI API project with access and credits for the configured models, a Higgsfield MCP connection with image and video model access, and a Google account with edit access to two workbooks and permission to create files in Drive. A signed-in `codex` CLI on PATH is used by some manual-run fallback paths. [n8n MCP Client](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-langchain.mcpclient/) |
| Private production inputs | Supply the approved campaign documents, reference frames and transcripts, CTA guidance, and competitor evidence listed in [SUBMISSION.md](SUBMISSION.md#private-inputs-for-live-production) through an approved channel. The submission supports a local preview without those inputs. |

## Preview with no provider calls

From the submission folder, use a Windows PowerShell session.

```powershell
Copy-Item -LiteralPath brief.example.json -Destination brief.json
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd ci
.\.venv\Scripts\python.exe studio.py
```

Copy the example only when creating a fresh local brief. Keep the last command running. The worker listens at `http://127.0.0.1:5688`. Its local queue and renders default to `deliveries/`. Set the process variable `STUDIO_OUTPUT` before launch to use a separate queue and output directory. For a fresh setup on the original editing machine, use a different output directory and avoid running two workers on port 5688.

In another PowerShell window, confirm the worker responds and send [the example input](examples/preview.json), `{"preview":true}`.

```powershell
Invoke-RestMethod http://127.0.0.1:5688/health
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:5688/plan `
  -Headers @{'X-Studio-Client'='n8n'} -ContentType application/json `
  -InFile examples/preview.json
```

The example returns `mode: preview`, 100 script slots across six apps, 20 scripts per language across five languages, three delivery formats, zero enabled videos, and zero paid requests. It plans work only.

To preview from n8n, import [studio-pipeline.json](studio-pipeline.json) into a new workflow and choose **Execute → From Run studio manually**. The export defaults to `preview`, is unpublished, and has both schedule nodes disabled. The local HTTP request in the workflow targets `http://host.docker.internal:5688`. If n8n runs directly on the same Windows host instead of in Docker, change the worker URLs to `http://127.0.0.1:5688` in the imported copy. Keep the worker local. Its client header identifies n8n requests and is not an authentication credential.

## Configure live production

1. In your ignored local `brief.json`, replace the account and script workbook placeholders and fill in approved product facts, sources, and competitor settings. Leave the quota, language list, and app keys consistent with the production mode. Only the configured Google account passes the worker's account check. Supply the private files at the paths listed in [SUBMISSION.md](SUBMISSION.md#private-inputs-for-live-production).
2. Create a second spreadsheet for costs. Copy `cost-workbook.example.json` to the ignored `cost-workbook.json` and put the spreadsheet ID in it. Create one tab per configured app using its exact `name` and paste [the header row](examples/cost-headers.tsv) into A1. Leave rows 2 onward available for the worker. The Summary dashboard from the original workspace is optional. The workflow's **check-google** mode can set up and verify the script tabs and Drive folders.
3. Set `OPENAI_API_KEY` through the worker's process environment or the supported local file path described in [.env.example](.env.example). Create Google OAuth and Higgsfield MCP OAuth credentials in your own n8n instance. The Google OAuth client needs the callback URL displayed by n8n and the Google Sheets and Drive APIs enabled. Assign your Google credential to the 31 HTTP Request nodes configured for `googleSheetsOAuth2Api` and your Higgsfield credential to the eight MCP Client nodes configured for `mcpOAuth2Api`. Confirm the OAuth flow can access the two workbooks and create and upload Drive files. [Google OAuth setup in n8n](https://docs.n8n.io/integrations/builtin/credentials/google/oauth-single-service/)
4. Verify FFmpeg and FFprobe are found by the worker process. From the checkout run `npx.cmd --no-install hyperframes doctor` and, if the browser is missing, `npx.cmd --no-install hyperframes browser ensure`. Set up the Whisper files at the paths above. Use fresh OAuth credentials and keep their exports out of Git.
5. Run the imported workflow's manual entry with **Manual run settings → mode** set to `check-google` against your test account. Confirm the intended tabs and Drive folders, then set the manual mode back to `preview` until you approve paid work.

## Character images and video settings

The prompt engineer assigns a new fictional adult presenter, outfit and setting to each ad. It requests one high-quality 4K GPT Image 2.6 reference through Higgsfield. The image reviewer checks the opening action, face, eyes, hands, light and framing before releasing the portrait to the video model. A failed review holds that ad. Check the reason in the worker response before retrying.

Edit the app entry in your local `brief.json` before creating a new batch. The example shows Hima's defaults. These options also work at the top level, with app settings taking precedence.

| Setting | Effect |
| --- | --- |
| `creatorPortrait` | `true` requests one 9:16 photograph. Hima uses this by default. Other apps default to a three-view sheet whose first panel supplies the opening portrait. |
| `creatorFraming` | In single-portrait mode choose `waist-up` for direct dialogue or `full-body` to include the complete figure and floor. |
| `subtitles` | Hima defaults to `false`. Other apps default to `true`. Disabling captions skips Romanization and preserves speech timing, the closing invitation check and the AI disclosure. |

Image and video resolution are independent. The video request defaults to `720p`. To request native 4K video for a whole new batch, set `"videoResolution": "4k"` at the **top level** of the brief. Check provider support and costs first. The 4K editor checks for a 2160 × 3840 source and holds unexpected dimensions for review. Existing batches retain their saved settings.

To confirm the installed worker version, check `imageDirection` in `/health` for `natural-portrait-v9`. Run the offline tests after updating the worker. Restart it when idle to load new code.

## Run after approving generation costs

| Run choice | What it does |
| --- | --- |
| **From Run studio manually** with `one-per-app-test` | Writes one Hindi script and makes one ad for each of the six apps. With the checkout's unchanged schedules disabled, use this manual mode for the small live test. |
| **From Generate 100 videos** | The imported copy disables this trigger. To use it, enable that node in the editor, leave the workflow unpublished, and select it from the editor's Execute menu. The manual branch writes 100 scripts, verifies them in Sheets, and generates 100 ads. |
| **Scheduled production** | Keep the test and full-run triggers disabled and the workflow unpublished during submission review. Before any future scheduling, review the intended trigger and run mode in your own instance. The local brief's `videosPerDay` caps the daily production route. |

Manual production modes release their own batches after Sheets verification. The example's `videosPerDay: 0` is a limit for the daily production route. Use `preview` for a cost-free test.

Watch n8n execution progress. A casting or dialogue quality issue may hold an individual script for review. For an interrupted manual run, select the same mode and check the pending batch before submitting work again. The queue can resume from existing provider job IDs and Drive deliveries.

## Expected live output

- A cited research brief, script JSON, and Fountain review copy under `deliveries/<batch>/`, plus one verified Google Sheets row per script in its app tab.
- Per-video folders containing the approved character reference, generated source, and `final-9x16.mp4`, `final-1x1.mp4`, and `final-16x9.mp4` for the current performance editing profile. Square and landscape reuse the vertical footage over a blurred background.
- Verified exports in Drive under `Studio Videos/<app>/<batch>/` and a row in the corresponding cost tab with the Drive links and available provider charges or quotes.

## What was verified

The sanitized export imported into an isolated, offline n8n 3.4.3 database as one inactive workflow with 126 nodes, unchanged wiring, zero credentials and zero executions. The worker's health and preview handlers can be checked without external services. The tests use synthetic reference data. Run them from the checkout.

```powershell
python -B -m unittest discover -s tests
python -B -m unittest discover -s ops
```

Execution of the imported workflow, Docker-to-worker access from a new install, fresh OAuth bindings and paid image or video quality remain unverified for this release. The bundled source targets the Windows worker environment described above.
