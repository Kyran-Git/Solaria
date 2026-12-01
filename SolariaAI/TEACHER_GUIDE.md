# Solaria Teacher Guide

Run **SolariaAI** and the **Minecraft host** on the teacher's Windows PC. Keep everything on loopback (`127.0.0.1`)—never share the startup token or port `8000` with students.

Share [STUDENT_GUIDE.md](STUDENT_GUIDE.md) with students, not these setup commands.

---

## [Python Setup]

Use Python `>=3.10` in PowerShell from the repository root (`<repo-root>`).

1. Create a virtual environment and install dependencies:

```powershell
cd .\SolariaAI
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[service]"
```

- `.[service]` includes inference, the Teacher Console, and PyTorch (`Real PyTorch` training).
- Use `pip install -e ".[service,export]"` if you will export `.pt` checkpoints to `.onnx`.
- Add `[dev]` (`pip install -e ".[dev,service,export]"`) to run `python -m solaria_classifier.testing`.

2. Save a shared token path so Minecraft and `SolariaAI` pair automatically, then start the service:

```powershell
$env:SOLARIA_STARTUP_TOKEN_FILE = "$env:LOCALAPPDATA\Solaria\startup-token.txt"

# Mock mode (synthetic results, shows mock warnings everywhere)
solaria-classifier serve --mock

# OR real ONNX model mode (reads <model>.onnx.metadata.json automatically)
solaria-classifier serve --model .\runs\lesson\model.onnx
```

- If `$env:SOLARIA_STARTUP_TOKEN_FILE` does not exist yet, `solaria-classifier serve` creates a random token there automatically. If neither `SOLARIA_STARTUP_TOKEN` nor `SOLARIA_STARTUP_TOKEN_FILE` is set, it prints a one-time token to the terminal.
- Optional flags: `--port 8000`, `--threshold 0.6`, `--data-dir <path>` (or `SOLARIA_DATA_DIR`, defaults to `SolariaAI/TrainingDataset`), `--runs-dir <path>` (or `SOLARIA_RUNS_DIR`, defaults to `runs/`).

---

## [Docker and Teacher Console Setup]

### Docker Status

- **Synthetic test container (included):** Run the offline validation suite in Docker:

```powershell
docker compose -f .\SolariaAI\compose.tests.yaml build
docker compose -f .\SolariaAI\compose.tests.yaml run --rm ai-tests
```

- **Service containers (`compose.yaml` / `compose.model.yaml`):** These target `Dockerfile.service`, which is not included in a clean checkout. Unless you provide your own `Dockerfile.service`, run the service using **[Python Setup]** above.

### Connect the Teacher Console

1. Open **http://127.0.0.1:8000/** in a browser on the teacher's machine.
2. Paste your token into **Startup bearer token** (without `Bearer`) and click **Connect**.
   - Read the token from `$env:LOCALAPPDATA\Solaria\startup-token.txt` (or the terminal if none was configured):

```powershell
Get-Content "$env:LOCALAPPDATA\Solaria\startup-token.txt"
```

3. Check **Service overview**:
   - **Mode** shows `MOCK · synthetic` (with a warning banner) or `ONNX · inference`.
   - **Model**, **Confidence threshold** (`60%` default), **In flight / pending**, and the 10 **Classes** appear.
4. Keep the token private; refreshing or clicking **Disconnect** clears it from the browser.

---

## [Minecraft Setup]

Minecraft `26.1.2` (Fabric) requires **Java 25**. Only the teacher's host computer needs the token and `SolariaAI`; students just join your LAN world.

1. Launch the Minecraft host from PowerShell with `JAVA_HOME` and the same token environment variable:

```powershell
$env:JAVA_HOME = '<path-to-java-25-jdk>'
$env:Path = "$env:JAVA_HOME\bin;$env:Path"
Remove-Item Env:SOLARIA_STARTUP_TOKEN -ErrorAction SilentlyContinue
$env:SOLARIA_STARTUP_TOKEN_FILE = "$env:LOCALAPPDATA\Solaria\startup-token.txt"

.\SolariaMC\gradlew.bat -p .\SolariaMC runClient
```

2. Open your LAN world and run `/solaria service health` in-game.
   - Expect `AI service ready` (`Model loaded.` for ONNX, or `MOCK: Synthetic result, not real recognition.` for mock mode).

---

## [Running a Lesson & Reviewing Scans]

### Classroom Flow

1. **Optional onboarding:** If you enable **Solaria Academy** (`/solaria intro enable` or `/solaria intro enroll <players>`), **Scan a drawing** stays locked until the student finishes the 3-room Orbit Builder mission—or until you run `/solaria intro unlock <players>`.
2. **Student scans:** Student opens the **Scanner Menu** (`Solaria Scanner` item or `/solariascan`) → **Scan a drawing** → **Open camera** → **Capture** → **Submit drawing**.
3. **Dual confirmation:** Student clicks **Yes, this is correct** in-game while you review in the Teacher Console (**Student Scans** tab).
4. **Travel & return:** Once both approvals are recorded (`ready`), the student clicks **Build** to teleport to `solariamod:<class>` in Creative flight. They explore the voxel sphere (plus rings on Saturn, Uranus, and Neptune), fly east (`+X`) for the labeled **Internal Structure** column (and west `-X` inside `solariamod:moon` for the **Moon Phases** gallery), and return with `/solaria return`.

### Reviewing in the `Student Scans` Tab

- **Player accordions:** Scans are grouped by pseudonymous player (`Player 1`, etc.) with **Expand all** / **Collapse all** buttons. Select a scan to open the sticky **Review classification** pane (**Clear selection** deselects it).
- **Approve or correct:** Pick **Correct classification**, set **Teacher decision** to **Approve / correct**, add an optional note (up to 500 characters, no personal info), and click **Save teacher decision**. Works even for `unknown` low-confidence scans if quality passed.
- **Reject:** For unsuitable quality-passing drawings, choose **Reject — request rescan**, add a short note, and save.
- **Quality failed:** Overrides are blocked when image quality fails (`too_dark`, `too_bright`, `no_drawing_found`, `low_contrast`, `drawing_too_small`, `drawing_off_centre`, `too_blurry`). Ask the student to fix lighting/framing and rescan.
- **Acknowledgements:** `waiting_student` (needs student confirmation), `ready` (both approved; student can click **Build**), `rejected` (student sees rescan notice). Max 20 overrides per scan; `REVIEW_CONFLICT` means reselect the row first.
- **Memory only:** Keeps the newest **200 scans** for **2 hours**; stopping `SolariaAI` clears everything.

---

## [Model Training & In-Game HUD]

Open the **Model Training** tab in the Teacher Console to demonstrate training live to the class or train a new checkpoint.

1. Pick a **Training mode**:
   - **Classroom Demo (fast preview):** Runs without PyTorch using simulated curves and real dataset thumbnails (or synthetic sketches). Does not change the live scanning model.
   - **Real PyTorch (trains checkpoint):** Trains a real classifier (`mobilenet_v3_small` default) in the background using `--data-dir` / `SOLARIA_DATA_DIR` (defaults to `SolariaAI/TrainingDataset/`, 80 drawings across 10 classes).
2. Set **Epochs** (`1`–`30`), optional **Advanced settings** (backbone, warm-up epochs, batch size, seed), and click **Start Training**.
3. Switch views in the top-right toggle:
   - **Classroom View:** Phase stepper (`Preparing` → `Warm-up` → `Fine-tuning` → `Ready`), **Watch the AI learn** epoch scrubber (`Play` / `Follow live`), **Accuracy journey**, **Classroom dataset balance**, and the 5-step preprocessing + augmentation showcase.
   - **Developer Diagnostics:** Loss curves, accuracy & macro F1, interactive 10x10 confusion matrix, coverage vs. accuracy, per-class metrics, misclassified samples, and run config/warnings.
4. **In-game Training HUD:** Students automatically see a compact top-right status pill while training runs (toggleable via `/solariatraining hide|show` or the Scanner Menu).

### Deploying a Trained Model for Live Scanning

`Real PyTorch` runs save `best.pt` under `runs/<run-id>/` (they do not auto-export to ONNX). To scan with your new model:

```powershell
solaria-classifier export .\runs\<run-id>\best.pt .\runs\<run-id>\model.onnx
solaria-classifier parity .\runs\<run-id>\best.pt .\runs\<run-id>\model.onnx
solaria-classifier serve --model .\runs\<run-id>\model.onnx
```

*(Note: `SolariaAI/TrainingDataset/` uses `the_sun/` which the Teacher Console aliases automatically. If you run the offline CLI `solaria-classifier train <data_dir>` directly, supply pre-split `train/`, `val/`, and `test/` folders using `sun` instead of `the_sun`.)*

---

## [Commands, Quizzes & Config]

### Commands

| Command | Who | What it does |
| --- | --- | --- |
| `/solaria` or `/solaria status` | Teacher (`level >= 2`) | Mod status, config check, and dimension IDs. |
| `/solaria service health` | Teacher (`level >= 2`) | Tests connection, auth token, threshold, and mock/real mode. |
| `/solaria config reload` | Teacher (`level >= 2`) | Reloads `config/solariamod.json` and custom quiz files. |
| `/solaria visit <planet>` | Teacher (`level >= 2`) | Teleports directly to `solariamod:<planet>` in Creative flight. |
| `/solaria intro enable \| disable` | Teacher (`level >= 2`) | Turns automatic Solaria Academy enrollment on/off for new players (`false` by default). |
| `/solaria intro rebuild` | Teacher (`level >= 2`) | Repairs the `solariamod:intro_hub` structure. |
| `/solaria intro enroll <players>` | Teacher (`level >= 2`) | Sends specific students into Solaria Academy. |
| `/solaria intro unlock [players]` | Teacher (`level >= 2`) | Unlocks scanning without finishing Academy. |
| `/solaria return` | Any player | Returns to the saved lesson location and game mode. |
| `/solaria quiz <body>` | Any player | Starts an 8-question quiz (12 built-in questions per body, English + Malay `ms`). |
| `/solaria intro [status \| join \| leave \| scanner \| chart]` | Any player | Academy status, enter/leave hub, get scanner, or view Star Chart (out of 10 bodies). |
| `/solariascan` | Any client | Opens the Scanner Menu (`Scan a drawing`, `Take a quiz`, Training HUD toggle). |
| `/solariatraining hide \| show` | Any client | Hides or shows the top-right Training HUD pill. |

### Teacher Quiz Overrides

Drop custom JSON files into `<minecraft-dir>/config/solariamod/quiz/<body>.json` (e.g. `mars.json`) and run `/solaria config reload`. Invalid files fall back to built-in questions with a warning in the server log.

### Key `config/solariamod.json` Settings

Strict JSON only (no comments, trailing commas, or unknown keys; max 64 KiB). Edit and run `/solaria config reload`:

- `service_url`: `"http://127.0.0.1:8000"` (loopback `127.0.0.1` or `[::1]` only)
- `teacher_permission_level`: `2` (`0`–`4`)
- `allow_manual_label_on_low_confidence`: `true`
- `low_effects`: `false` (set `true` to reduce arrival particles)
- `connect_timeout_ms` (`3000`), `request_timeout_ms` (`30000`)
- `max_scan_bytes` (`2097152`), `max_scan_chunks` (`256`), `scan_chunk_timeout_ms` (`15000`), `scan_from_file_enabled` (`false`)

---

## [Troubleshooting]

| Problem | Fix |
| --- | --- |
| `compose.yaml` fails looking for `Dockerfile.service` | Use **[Python Setup]** (`solaria-classifier serve`) on a clean checkout. |
| `SERVICE_TOKEN_MISSING` | Launch Minecraft from a PowerShell session with `SOLARIA_STARTUP_TOKEN_FILE` (or `SOLARIA_STARTUP_TOKEN`) set. |
| `UNAUTHORIZED` | Token mismatch. Clear any stale `$env:SOLARIA_STARTUP_TOKEN`, check `$env:LOCALAPPDATA\Solaria\startup-token.txt`, relaunch Minecraft, and reconnect the console. |
| Java / Gradle launch fails | Verify `JAVA_HOME` points to a **Java 25** JDK (`.\SolariaMC\gradlew.bat -p .\SolariaMC --version`). |
| `Scan a drawing` locked / `INTRO_REQUIRED` | Student hasn't finished **Solaria Academy**. Have them complete it or run `/solaria intro unlock <player>`. |
| `TRAINING_UNAVAILABLE` in `Real PyTorch` mode | Ensure `pip install -e ".[service]"` is installed in the active venv and `--data-dir` (or `SolariaAI/TrainingDataset/`) exists. |
| `QUALITY_REJECTED` | Improve paper lighting, contrast, focus, or framing per the hint and rescan. |
| `REVIEW_CONFLICT` / `NOT_FOUND` | Reselect the row (updated elsewhere) or ask for a new scan (200-scan / 2-hour memory limit or service restarted). |
| Screen clipped in Minecraft | Adjust **GUI Scale** (1–4) or resize the window and reopen the scanner. |

---

### End-of-Lesson Checklist

1. Finish pending reviews in **Student Scans**.
2. Click **Disconnect** in the Teacher Console and close the tab.
3. Stop `SolariaAI` with `Ctrl+C` in PowerShell (clears in-memory scans; your token file stays saved for next time).
