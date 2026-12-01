# SolariaAI & Classroom Teacher Guide

This guide covers setting up and running **SolariaAI**, pairing it with **SolariaMC**, reviewing student scans, using the **Model Training** workspace and in-game **Training HUD**, and managing **Solaria Academy**, **3D dimensions**, **quizzes**, and **mod configuration**.

Commands below use **Windows PowerShell** from the repository root (`<repo-root>`), with no hardcoded drive paths.

---

## End-to-End Classroom Flow

Solaria runs entirely on the teacher's machine and local classroom network with no cloud services or external uploads:

1. **Optional onboarding (Solaria Academy):** If enabled or enrolled by the teacher, students complete the 3-room Orbit Builder mission inside `solariamod:intro_hub` to unlock **Scan a drawing** (or the teacher unlocks them with `/solaria intro unlock`).
2. **Draw, capture, and relay:** A student sketches a celestial body on paper, opens the **Scanner Menu** (`solariamod:scanner` item or `/solariascan`), picks **Scan a drawing**, captures a frame using the Windows webcam, and clicks **Submit drawing**. The client sends JPEG chunks to the Minecraft host, which relays them over loopback HTTP (`127.0.0.1:8000`, Bearer-authenticated) to `SolariaAI`.
3. **Clean, check quality, and classify:** `SolariaAI` perspective-warps the page, runs 7 ordered quality checks (`too_dark`, `too_bright`, `no_drawing_found`, `low_contrast`, `drawing_too_small`, `drawing_off_centre`, `too_blurry`), normalizes lighting, and runs ONNX Runtime inference (or `--mock` synthetic output). Predictions below the `0.60` confidence threshold return `unknown`.
4. **Dual confirmation:** In-game, the student confirms the prediction (**Yes, this is correct**). On the teacher's browser at `http://127.0.0.1:8000/`, the teacher reviews, approves, corrects, or rejects the scan in the **Student Scans** tab (**Save teacher decision**).
5. **Host polling, acknowledgement, and travel:** The Minecraft host polls `GET /v1/reviews/<scan_id>` and sends revision-bound acknowledgements to `POST /v1/reviews/<scan_id>/ack` (`waiting_student`, `ready`, or `rejected`). Once `ready` (both approvals recorded), the **Build** button activates in the student's scanner screen. Clicking **Build** teleports the student into `solariamod:<class>` in Creative flight.
6. **Explore, quiz, and return:** Students inspect the full-scale voxel sphere (with ring systems on Saturn, Uranus, and Neptune), fly east (`+X`) to study the labeled **Internal Structure** column (and west `-X` inside `solariamod:moon` for the 8-sphere **Moon Phases** gallery), track progress on their **Star Chart**, earn **Explorer** advancements, read the **Oracle Index** in-game wiki, take **In-game Quizzes**, and run `/solaria return` to restore their exact saved lesson dimension, coordinates, and game mode.

---

## 1. Run SolariaAI (Local Python & Container Notes)

### Recommended: Local Python Service

`SolariaAI` runs natively on Windows with Python `>=3.10`. Keep port **8000** free and bind only to loopback (`127.0.0.1`) on the teacher's machine; do not expose port 8000 to students or the LAN.

1. Create and activate a virtual environment inside `SolariaAI`:

```powershell
cd .\SolariaAI
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

2. Install the package and dependencies (`torch>=2.1` and `torchvision>=0.16` are base dependencies, so `[service]` already supports `Real PyTorch` training and `solaria-classifier train`):

- For **inference, Teacher Console, and `Real PyTorch` training**:

```powershell
pip install -e ".[service]"
```

- To also export checkpoints (`solaria-classifier export` and `solaria-classifier parity`), add `[export]` (installs `onnx` and `onnxscript`); add `[dev]` (`pytest`, `ruff`, `jsonschema`) when running `python -m solaria_classifier.testing`:

```powershell
pip install -e ".[service,export]"
```

*(Note: `requirements.txt` and `requirements-base.txt` cover `torch`, `torchvision`, `numpy`, `Pillow`, `pyyaml`, `onnx`, and `onnxruntime`, but omit `opencv-python-headless`, `onnxscript`, and `[dev]` test tools—using `pip install -e ".[service,export]"` installs all service and export extras.)*

3. Start the service in **mock** mode (for classroom dry runs without a trained ONNX file) or **ONNX model** mode:

```powershell
# Optional: persist a private startup token in a shared host file so Minecraft reads it automatically
$env:SOLARIA_STARTUP_TOKEN_FILE = "$env:LOCALAPPDATA\Solaria\startup-token.txt"

# Mock mode (synthetic results; displays mock warning banners everywhere)
solaria-classifier serve --mock

# Real ONNX model mode (reads <model>.onnx.metadata.json automatically, or pass --metadata)
solaria-classifier serve --model .\runs\lesson\model.onnx
```

#### Startup Token & CLI Options

- **Authentication precedence:** `SOLARIA_STARTUP_TOKEN` (if nonempty) overrides `SOLARIA_STARTUP_TOKEN_FILE`. If `SOLARIA_STARTUP_TOKEN_FILE` is set and the file does not exist yet, `solaria-classifier serve` generates a secure token into that file automatically (`0o600`). If neither environment variable is set on `127.0.0.1`, the server generates an ephemeral token for that session and prints it to stdout.
- **Keep the token private:** Treat it like a password. Never share it with students, embed it in URLs, or show it while screen sharing.
- **Useful `solaria-classifier serve` flags:**
  - `--host 127.0.0.1` (default) or `0.0.0.0` (requires a configured token; for container bindings only)
  - `--port 8000` (default)
  - `--threshold 0.6` (default confidence threshold; predictions below threshold become `unknown`)
  - `--data-dir <path>` (or `SOLARIA_DATA_DIR` env var; auto-discovers `SolariaAI/TrainingDataset` if unset)
  - `--runs-dir <path>` (or `SOLARIA_RUNS_DIR` env var; defaults to `runs/` in the working directory)
  - `--scenario <name>` (mock mode only: `success`, `low_confidence`, `quality_blur`, `quality_no_page`, `model_unavailable`, `slow`)
  - `--workers 2`, `--queue-size 30`, `--timeout 15.0`, `--max-upload-bytes 2097152`, `--max-image-pixels 4000000`

### Docker & Compose Status

- **Synthetic test container (included):** `SolariaAI/Dockerfile` and `SolariaAI/compose.tests.yaml` are tracked in the repository and build/run the offline synthetic test suite (`python -m solaria_classifier.testing` with no network or host ports).
- **Service Compose files (`compose.yaml` / `compose.model.yaml`):** `SolariaAI/compose.yaml` (and its real-model override `SolariaAI/compose.model.yaml`) target a `Dockerfile.service` build (`image: solaria-ai-service:local`, `SOLARIA_STARTUP_TOKEN_FILE=/var/lib/solaria/startup-token.txt` on the `service-credentials` volume, `127.0.0.1:8000:8000`, and read-only `SOLARIA_MODEL_DIR` mount). **`Dockerfile.service` and `requirements-service.txt` are not present in a clean checkout**, so `docker compose -f SolariaAI/compose.yaml up` will fail to build unless you provide `Dockerfile.service`. Use the local Python `solaria-classifier serve` workflow above on a clean checkout.

---

## 2. Launch Minecraft & Configure SolariaMC

### Pair and Launch the Host World

- **Requirements:** Minecraft `26.1.2`, Fabric Loader `>=0.19.3`, Fabric API `0.155.2+26.1.2`, and **Java 25**. (`SolariaMC` also bundles/uses Oracle Index `2.0.0` and Architectury `20.1.17`.)
- **Host-only pairing:** Only the computer hosting the LAN world needs `SolariaAI` and the startup token. Students join the LAN world normally and never receive the token.
- The Minecraft host reads `SOLARIA_STARTUP_TOKEN` (if nonempty) or `SOLARIA_STARTUP_TOKEN_FILE` **once when launched**. Launch from a PowerShell session where Java 25 and the token variable are set:

```powershell
$env:JAVA_HOME = '<path-to-java-25-jdk>'
$env:Path = "$env:JAVA_HOME\bin;$env:Path"
Remove-Item Env:SOLARIA_STARTUP_TOKEN -ErrorAction SilentlyContinue
$env:SOLARIA_STARTUP_TOKEN_FILE = "$env:LOCALAPPDATA\Solaria\startup-token.txt"

.\SolariaMC\gradlew.bat -p .\SolariaMC runClient
```

Once in the host world, run `/solaria service health` (requires `teacher_permission_level`, default `2`) to confirm the host can reach `SolariaAI`, authenticate, and verify the 10-class contract.

### Host Configuration (`config/solariamod.json`)

`SolariaMC` reads `config/solariamod.json` in the Minecraft game/server directory. Parsing is **strict JSON** (no comments, trailing commas, or duplicate keys; maximum file size **64 KiB**; unknown keys are rejected). Edit the file and run `/solaria config reload` to apply changes without restarting.

| Setting | Default | Description |
| --- | --- | --- |
| `service_url` | `"http://127.0.0.1:8000"` | Base URL for `SolariaAI`. Must be literal HTTP(S) loopback (`127.0.0.1` or `[::1]`) with no path, query, fragment, or userinfo. |
| `connect_timeout_ms` | `3000` | HTTP connect timeout (`1`–`300000` ms). |
| `request_timeout_ms` | `30000` | HTTP request timeout (`1`–`300000` ms; must be `>= connect_timeout_ms`). |
| `teacher_permission_level` | `2` | Required permission level (`0`–`4`) for teacher-gated commands (`/solaria`, `/solaria service health`, `/solaria config reload`, `/solaria visit`, and `/solaria intro enable|disable|rebuild|enroll|unlock`). |
| `allow_manual_label_on_low_confidence` | `true` | Allows teacher console approval/override when quality passes even if model confidence is below threshold (`unknown`). |
| `low_effects` | `false` | Reduces extra particle effects (e.g., on dimension arrival) for lower-end machines. |
| `max_scan_bytes` | `2097152` | Maximum JPEG upload size from a student client (`65536`–`16777216` bytes; default 2 MiB). |
| `max_scan_chunks` | `256` | Maximum upload chunks per scan (`1`–`2048`). |
| `scan_chunk_timeout_ms` | `15000` | Per-upload chunk timeout (`1000`–`120000` ms). |
| `scan_from_file_enabled` | `false` | Optional file-scan toggle (webcam capture is standard). |
| `blocks_per_tick` | `256` | Placement rate limit (`1`–`4096`). |
| `build_anchor_offset` | `{"x": 0, "y": 0, "z": 5}` | Anchor offset (`-1024`–`1024` per axis). |
| `max_extent_blocks` | `500` | Maximum bounding-box edge length (`1`–`1000000`; dimension height is 512). |
| `blocks_per_unit` | `1.0` | Scale factor (`0.01`–`64`). |

---

## 3. Connect the Teacher Console

1. Open **http://127.0.0.1:8000/** in a browser on the teacher's machine.
2. Paste the startup token into **Startup bearer token** (without `Bearer`) and click **Connect**.
   - The HTML/CSS/JS page itself is public, while all `/v1/*` APIs require the Bearer token.
   - The token is held only in page memory (never saved to browser storage) and is cleared on **Disconnect** or page refresh.
3. Check **Service overview**:
   - **Mode** (`MOCK · synthetic` or `ONNX · inference`), **Model**, **Confidence threshold**, **In flight / pending**, and the 10 **Classes** chips.
   - When `--mock` mode is active, expect **`MOCK MODE · Synthetic result, not real recognition.`** in Service overview and **`Synthetic result, not real recognition.`** inside the scan review panel.
4. Use the two top workspace tabs to switch between **Student Scans** and **Model Training**.

---

## 4. Review Student Scans (`Student Scans` Tab)

The **Student Scans** tab uses a master-detail layout and polls `/v1/reviews` every **3 seconds** (or immediately via **Refresh**).

### Player-Grouped Feed & Sticky Review Pane

- **Left pane (Student scan results):** Scans are grouped into collapsible accordions by pseudonymous student ID (`Player 1`, etc.), showing scan counts and status pills. Use **Expand all** / **Collapse all** in the header to manage groups.
- **Right pane (Review classification):** Stays sticky as you scroll. Click **Clear selection** to deselect the current scan.
- **Inspect before acting:** Confirm the pseudonymous student/request ID, check the mock warning if shown, inspect the cleaned drawing thumbnail, **Original AI result**, **Quality / reason**, **Effective classification**, **Top-3 predictions**, and **Teacher override history**.

### Approve, Correct, or Reject

- **Approve or correct (quality-passing scans):**
  1. Select the intended label under **Correct classification**.
  2. Set **Teacher decision** to **Approve / correct**.
  3. Optionally add a **Teacher note** (up to 500 characters; avoid personal student details).
  4. Click **Save teacher decision**.
  - Approval may keep the AI's predicted label or correct an error (including correcting an `unknown` low-confidence scan when image quality passed). Overrides preserve the original AI prediction and append to **Teacher override history**.
- **Reject — request rescan:**
  - For a quality-passing but off-topic or unreadable drawing, set **Teacher decision** to **Reject — request rescan**, add a short note explaining why, and click **Save teacher decision**.
- **Failed quality checks:**
  - If `Quality / reason` failed (`too_dark`, `too_bright`, `no_drawing_found`, `low_contrast`, `drawing_too_small`, `drawing_off_centre`, `too_blurry`), overrides—including rejection writes—are blocked. Ask the student to fix framing, focus, or lighting using the quality hint and scan again.

### Host Acknowledgement & Conflict Rules

| Minecraft Status | Meaning |
| --- | --- |
| Not acknowledged | No host acknowledgement has arrived yet for the current teacher revision. |
| `waiting_student` | Host recorded the teacher's decision; waiting for the student to click **Yes, this is correct**. |
| `ready` | Both teacher and student approvals are recorded on the host. The student's **Build** button is now active so they can click **Build** and teleport to the celestial body dimension. |
| `rejected` | Host acknowledged the teacher's rescan request and updated the student's scanner screen. |

- Any new teacher revision clears the previous host acknowledgement. Changing the label or rejecting clears prior student agreement.
- If another console window modified the scan, the server returns `REVIEW_CONFLICT` to block stale writes—reselect the scan row to load the latest revision before acting.
- Each scan allows at most **20 overrides**; ask for a fresh scan if that limit is reached.
- **Volatility & privacy:** Only the newest **200 scans** are kept in memory, expiring after **2 hours** on access. Restarting `SolariaAI` discards all scans, thumbnails, decisions, and acknowledgements.

---

## 5. Model Training Visualization & Live In-Game HUD (`Model Training` Tab)

Teachers can demonstrate how the neural network learns directly in the browser and broadcast live progress into students' Minecraft HUDs.

### Modes & Controls

- **Training mode:**
  - **`Classroom Demo (fast preview)`** (`demo`, default): Runs without PyTorch using simulated learning curves and real thumbnails from the configured dataset (or synthetic sketches if no dataset is found). Displays a banner noting it does not replace the live Minecraft ONNX model.
  - **`Real PyTorch (trains checkpoint)`** (`real`): Trains a real classifier in a background thread (requires PyTorch and an available dataset).
- **Primary controls:** Choose **Epochs** (`1`–`30`), click **Start Training** or **Stop Training**, switch between past runs in the run dropdown, and click **Refresh**.
- **Advanced settings:** **Backbone** (default `mobilenet_v3_small`; also supports `mobilenet_v3_large`, `resnet18`, `efficientnet_b0`), **Warm-up epochs**, **Batch size** (`2`–`64`, default `16` in the console), and **Random seed** (`42`).
- **Directories:** Dataset discovery checks `--data-dir` / `SOLARIA_DATA_DIR`, falling back to `SolariaAI/TrainingDataset/` when present. Run telemetry (`training_run.json`) and checkpoints (`best.pt`) are written under `--runs-dir` / `SOLARIA_RUNS_DIR` (defaults to `runs/`).

### Two Audience Views

- **`Classroom View`:**
  - **4-step phase stepper:** `Preparing` → `Warm-up` → `Fine-tuning` → `Ready`, plus live epoch, live accuracy, and best accuracy readouts.
  - **Watch the AI learn:** Scrub across epochs (or click **Play** / toggle **Follow live**) to see up to 10 tracked validation drawings and how the model's top guesses and confidence evolve.
  - **Accuracy journey:** Validation accuracy across warm-up and fine-tuning epochs.
  - **Classroom dataset balance:** Train / Validation / Test totals and per-class stacked bars across all 10 classes.
  - **How Solaria sees a drawing:** 5-step pipeline (`1. Crop to ink`, `2. Center on square`, `3. Resize to 224 px`, `4. Practice copies`, `5. Score 10 planets`) and the **Augmentation showcase** (`Tilted`, `Zoomed`, `Textured`).
- **`Developer Diagnostics`:**
  - **Loss curves** (train vs. validation loss) and **Accuracy & macro F1** curves.
  - Interactive **10x10 Confusion matrix** (hover or click cells to inspect true vs. predicted counts).
  - **Coverage vs accuracy** table across confidence thresholds and **Per-class metrics** (support, accuracy, precision, recall, F1).
  - **Misclassified validation samples** gallery and **Run config, environment & warnings**.

### Live In-Game Training HUD (`TrainingHudOverlay`)

While `SolariaAI` is connected, `HostTrainingPoller` on the Minecraft host polls `GET /v1/training/status` (every 2s while running, 5s idle, 15s offline; keeping completed status visible for 25s and failed status for 10s) and pushes `solariamod:training_status_v1` packets to connected students.
- Students see a compact ceramic-slate status pill in the top-right corner (`TrainingHudOverlay`, automatically adjusting for potion/effect icons and hiding in `F3` debug or Solaria modal screens).
- Anyone can hide or show the HUD via `/solariatraining hide|show` or the **Hide HUD** / **Show HUD** toggle inside the **Scanner Menu**.

### Promoting a Trained Model to Live Scanning

`Real PyTorch` runs in the Teacher Console save `best.pt`, `resolved_config.json`, `metrics.json`, and `training_run.json` under the runs directory—they do **not** automatically export ONNX or hot-swap the live scanning model. To use a trained checkpoint for live student scanning:

```powershell
# 1. Export the PyTorch checkpoint to ONNX (+ model.onnx.metadata.json)
solaria-classifier export .\runs\<run-id>\best.pt .\runs\<run-id>\model.onnx

# 2. Verify ONNX vs PyTorch numerical parity (tolerance 1e-4)
solaria-classifier parity .\runs\<run-id>\best.pt .\runs\<run-id>\model.onnx

# 3. Stop the running service and restart with --model
solaria-classifier serve --model .\runs\<run-id>\model.onnx
```

Confirm in **Service overview** that **Mode** shows `ONNX · inference` (and no mock warning banner appears), in `/solaria service health` that it reports `Model loaded.`, or in raw `GET /v1/health` JSON that `mock: false` and `model_loaded: true`.

---

## 6. SolariaMC Classroom Management, Quizzes & Exploration

### Solaria Academy (`solariamod:intro_hub`)

- **Opt-in onboarding:** Automatic Academy enrollment defaults to **disabled** (`ENABLED = false`). When enabled for new joiners—or when a teacher enrolls specific students—those students enter the enclosed 3-room **Orbit Builder** hub (`Adventure` mode):
  - **Stage 1 (West Room):** Inner Worlds (Mercury, Venus, Earth, Mars)
  - **Stage 2 (North Room):** Outer Worlds + Moon (Jupiter, Saturn, Uranus, Neptune, Moon)
  - **Stage 3 (East Room):** Ringed Giants timed challenge (`START` button, 120s, `-10s` penalty per wrong guess)
- **Why `Scan a drawing` can be locked:** If a student is enrolled in (or subject to) an unfinished Academy mission, **Scan a drawing** in the Scanner Menu is disabled with the tooltip *"Complete the Solaria Academy mission to unlock the scanner."* They unlock it by completing the 3-stage Orbit Builder and exiting, or when the teacher runs `/solaria intro unlock [players]`.

### 3D Celestial Dimensions & Learning Features

- **10 dimensions (`solariamod:<class>`):** `earth`, `moon`, `mercury`, `venus`, `mars`, `jupiter`, `saturn`, `uranus`, `neptune`, and `sun` (bodies are not to scale with one another).
- **Creative flight & visuals:** Arrival places the player in **Creative** flight facing the voxel body (Saturn, Uranus, and Neptune include ring systems; `sun`, `jupiter`, `venus`, `saturn`, `neptune`, `uranus`, and `mercury` include a `+X/+Z` cutaway).
- **Internal Structure columns (`+X`):** Fly east (`+X`) of any body to inspect its 17×17 stratigraphic **Internal Structure** column with floating layer labels.
- **Moon Phases gallery (`-X`):** Inside `solariamod:moon`, fly west (`-X`) to explore the 8-sphere **Moon Phases** gallery (New Moon through Waning Crescent). There is no separate moon-phases dimension.
- **Star Chart, Advancements & Wiki:** Students track visited bodies out of 10 with `/solaria intro chart`, unlock **Explorer** advancements (`solariamod:explorer/<id>`), and read the **Oracle Index** in-game astronomy wiki (`SolariaMC/wiki/`).
- **Returning to class:** `/solaria return` teleports the player back to their exact saved lesson dimension, coordinates, yaw/pitch, and original game mode (and also exits Solaria Academy).

### In-Game Quizzes & Teacher JSON Overrides

- **Built-in bank:** 10 celestial bodies × 12 questions each (120 questions total). Each session picks **8 questions** sorted `easy` → `medium` → `hard` across 4 types (`multiple_choice`, `true_false`, `order`, `match`), with English (`en`) and optional Malay (`ms`, used automatically when the client's Minecraft language starts with `ms`). Best and last scores are persisted per player.
- **How students start:** Scanner Menu → **Take a quiz**, or `/solaria quiz <body>`.
- **Teacher JSON overrides:** Place custom files at `<minecraft-dir>/config/solariamod/quiz/<body>.json` (e.g. `mars.json`) and run `/solaria config reload`. If an override file fails validation, `QuizServer` logs a warning and keeps the built-in questions for that body.

### In-Game Command Reference

| Command | Who | Purpose |
| --- | --- | --- |
| `/solaria` or `/solaria status` | Teacher (`level >= 2`) | Shows mod status, config validity, and dimension IDs. |
| `/solaria service health` | Teacher (`level >= 2`) | Checks `SolariaAI` `/v1/health`, token auth, threshold, mock/real status, and 10-class contract. |
| `/solaria config reload` | Teacher (`level >= 2`) | Reloads `config/solariamod.json` and `<config>/solariamod/quiz/*.json` overrides. |
| `/solaria visit <planet>` | Teacher (`level >= 2`) | Teleports directly to `solariamod:<planet>` in Creative flight (requires completed/unlocked Academy status if enrolled). |
| `/solaria intro enable \| disable` | Teacher (`level >= 2`) | Turns automatic Solaria Academy enrollment on or off for first-time joiners. |
| `/solaria intro rebuild` | Teacher (`level >= 2`) | Repairs the bounded `solariamod:intro_hub` structure without affecting other dimensions. |
| `/solaria intro enroll <players>` | Teacher (`level >= 2`) | Enrolls specified players into Solaria Academy. |
| `/solaria intro unlock [players]` | Teacher (`level >= 2`) | Marks the Academy mission complete and unlocks scanning (defaults to command runner if omitted). |
| `/solaria return` | Any player | Returns from a planet dimension or Solaria Academy to the saved lesson location and game mode. |
| `/solaria quiz <body>` | Any player | Starts an 8-question quiz for the specified celestial body. |
| `/solaria intro [status \| join \| leave \| scanner \| chart]` | Any player | Checks Academy progress, joins/leaves the hub, reclaims the scanner item, or prints the 10-body Star Chart. |
| `/solariascan` | Any client | Opens the ceramic-slate **Scanner Menu** (`Scan a drawing`, `Take a quiz`, HUD toggle). |
| `/solariatraining hide \| show` | Any client | Hides or shows the top-right in-game **Training HUD** pill. |

---

## 7. Dataset Layout & Offline Training Notes

- **`SolariaAI/TrainingDataset/`:** Ships with **80 `.jpg` drawings** (8 per class across 10 flat folders). Note that the Sun folder is named `the_sun/` (`earth`, `jupiter`, `mars`, `mercury`, `moon`, `neptune`, `saturn`, `the_sun`, `uranus`, `venus`).
  - In the Teacher Console (**Model Training** tab), `training_telemetry.py` (`inspect_dataset()`) supports both pre-split `train/val/test` directories and flat class folders like `TrainingDataset/`, automatically aliasing `the_sun` → `sun` in memory and performing a non-mutating 70/20/10 split.
- **Offline CLI training (`solaria-classifier train`):**
  - `data.py`'s `build_datasets()` expects an already-split dataset directory containing `train/`, `val/`, and `test/` subdirectories with canonical lowercase class names (`sun`, not `the_sun`).
  - For real classroom datasets, use `prepare_dataset_from_manifest()` to create a strictly **participant-disjoint** 70% train / 20% validation / 10% test split (requires at least 3 distinct `participant_code`s) and inspect SHA-256 exact-duplicate and 8×8 perceptual near-duplicate leakage warnings across all split pairs (`train`/`val`, `train`/`test`, `val`/`test`).
  - Default backbone is `mobilenet_v3_small` (also supports `mobilenet_v3_large`, `resnet18`, `efficientnet_b0`), trained with 2 frozen warm-up epochs (`lr=3e-4`) followed by unfrozen fine-tuning (`lr=1e-5`).
- **No automatic dataset capture:** Runtime student scans, teacher approvals, and corrections in `Student Scans` are volatile and are **never** saved into `TrainingDataset/` or used for online learning.

---

## 8. End Lesson Safely, Automated Tests & Troubleshooting

### End of Lesson

1. Resolve any pending student reviews in **Student Scans**.
2. Click **Disconnect** in the Teacher Console and close the browser tab (clears the token from page memory).
3. Stop `SolariaAI` (`Ctrl+C` in its PowerShell window). Stopping the service discards all volatile scans and acknowledgements; if you used `SOLARIA_STARTUP_TOKEN_FILE`, that credential file stays on disk for the next lesson unless you delete it to rotate the token.

### Automated Validation

Run offline verification before or after making changes:

```powershell
# SolariaAI synthetic checks (from SolariaAI/ with dev+service+export installed)
cd .\SolariaAI
python -m solaria_classifier.testing

# Or via Docker using the tracked synthetic test container:
docker compose -f .\SolariaAI\compose.tests.yaml build
docker compose -f .\SolariaAI\compose.tests.yaml run --rm ai-tests

# SolariaMC verification suite (from repo root, requires Java 25)
.\SolariaMC\gradlew.bat -p .\SolariaMC test
```

*(Note: `python -m solaria_classifier.testing` and `compose.tests.yaml` exercise synthetic inference, schema checks, lint, pytest, ONNX export/parity, and review/ack contracts; they do not test live webcams or LAN gameplay.)*

### Troubleshooting

| Problem | Action |
| --- | --- |
| `compose.yaml` build fails looking for `Dockerfile.service` | `Dockerfile.service` is not in a clean checkout. Use the local Python `solaria-classifier serve` workflow in Section 1. |
| Port 8000 already in use | Stop the conflicting local process or pass `--port <free-port>` (and update `service_url` in `config/solariamod.json`). Do not bind to LAN. |
| `SERVICE_TOKEN_MISSING` | On the Minecraft host, verify `SOLARIA_STARTUP_TOKEN_FILE` (or `SOLARIA_STARTUP_TOKEN`) is set in the **same** PowerShell session that launches Minecraft, and the file is readable. |
| `UNAUTHORIZED` | Host or browser token does not match the running `SolariaAI` process. Ensure no stale `SOLARIA_STARTUP_TOKEN` overrides `SOLARIA_STARTUP_TOKEN_FILE`, restart Minecraft from that shell if changed, and reconnect the Teacher Console. |
| Java / Gradle launch fails | Point `JAVA_HOME` and `Path` to an installed **Java 25** JDK and run `.\SolariaMC\gradlew.bat -p .\SolariaMC --version`. |
| `Scan a drawing` button is locked | The student is enrolled in an incomplete **Solaria Academy** mission. Have them finish the Orbit Builder in `solariamod:intro_hub` or run `/solaria intro unlock <player>`. |
| `INTRO_REQUIRED` on `/solaria visit` or **Build** | Complete or unlock Solaria Academy before traveling to a planet dimension. |
| `TRAINING_UNAVAILABLE` in **Real PyTorch** mode | Install the package with PyTorch (`pip install -e ".[service]"`—or `".[service,export]"` for ONNX export) and ensure a valid dataset is configured (`--data-dir` / `SOLARIA_DATA_DIR` or `SolariaAI/TrainingDataset/`). |
| `QUALITY_REJECTED` on student scan | Follow the quality hint (flat paper, brighter even light, sharper focus, centered drawing) and rescan. |
| `REVIEW_CONFLICT` in Teacher Console | Another tab/user updated that scan. Click **Clear selection** or reselect the row to load the latest revision. |
| Scan disappears / `NOT_FOUND` | Exceeded the 200-scan cap, expired after 2 hours, or `SolariaAI` was restarted. Ask the student to rescan. |
| UI elements clipped in Minecraft | Adjust Minecraft **GUI Scale** (1–4 are supported by `UiLayoutMetrics`) or resize the window, then reopen the screen. |

---

## Quick Teacher Checklist

- **Before class:** Start `SolariaAI` (`solaria-classifier serve --mock` or `--model <onnx>`) → verify mode (`MOCK` vs `ONNX`) → connect Teacher Console at `http://127.0.0.1:8000/` → launch Minecraft host with Java 25 and matching token env var → run `/solaria service health` → decide whether to run `/solaria intro enable` (or leave Academy opt-in) → test one scan, approval, **Build**, and `/solaria return`.
- **Share with students:** Give students [STUDENT_GUIDE.md](STUDENT_GUIDE.md), **never** the startup token or host credential file.
- **During class:** Verify pseudonymous player ID → inspect quality & predictions → approve, correct, or request rescan → confirm `ready` acknowledgement so students can click **Build** → optionally showcase **Classroom View** + in-game **Training HUD**.
- **After class:** Resolve pending reviews → **Disconnect** and close the console tab → stop `SolariaAI`.
