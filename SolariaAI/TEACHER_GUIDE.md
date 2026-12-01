# Solaria Teacher Guide

Run **Solaria** on your Windows PC. Students join your Minecraft LAN world—only your computer needs Python, the AI service, and the private startup password.

Give students [STUDENT_GUIDE.md](STUDENT_GUIDE.md), not this guide.

> **Before you start:** Make sure **Python 3.10+** and **Java 25** are installed on your PC. Open PowerShell inside your main `Solaria` folder (right-click the folder → **Open in Terminal**).

---

## [Python Setup]

Run this once in PowerShell from the `Solaria` folder to install everything needed for scanning, training, and exporting models:

```powershell
python -m venv .\SolariaAI\.venv
.\SolariaAI\.venv\Scripts\python.exe -m pip install --upgrade pip
.\SolariaAI\.venv\Scripts\python.exe -m pip install -e ".\SolariaAI[service,export]"
```

---

## [Docker and Teacher Console Setup]

> **New to Option A and Option B?** Read [OPTION_A_VS_OPTION_B.md](OPTION_A_VS_OPTION_B.md) for a plain-English guide to how Practice Mode and Real AI Mode work, why `model.onnx` is needed, and how `SolariaAI` connects to Minecraft.

### Option A — Practice Mode (No Trained Model Needed)

Starts the service with pretend test answers (you will see a `"Synthetic result, not real recognition"` warning). Paste this into PowerShell from the `Solaria` folder and leave the window open:

```powershell
$env:SOLARIA_STARTUP_TOKEN_FILE = "$env:LOCALAPPDATA\Solaria\startup-token.txt"
.\SolariaAI\.venv\Scripts\solaria-classifier.exe serve --mock --runs-dir .\SolariaAI\runs
```

> **This is normal:** The window stops at `SolariaAI MOCK (synthetic) listening on 127.0.0.1:8000` and seems to hang. The service is running and waiting for requests. Leave this window open and do the remaining steps in a **second** PowerShell window. Press **Ctrl+C** here only when you want to stop the service.

### Option B — Real AI Model Mode

Use this once you have a trained `model.onnx` file (for example in `SolariaAI\runs\classroom\model.onnx`). Paste this into PowerShell from the `Solaria` folder and leave the window open:

```powershell
$env:SOLARIA_STARTUP_TOKEN_FILE = "$env:LOCALAPPDATA\Solaria\startup-token.txt"
.\SolariaAI\.venv\Scripts\solaria-classifier.exe serve --model .\SolariaAI\runs\classroom\model.onnx --runs-dir .\SolariaAI\runs
```

### Open the Teacher Console in Your Browser

1. Open a quick PowerShell window and copy your private startup password to your clipboard:

```powershell
Get-Content "$env:LOCALAPPDATA\Solaria\startup-token.txt" | Set-Clipboard
```

2. Open **http://127.0.0.1:8000/** in your web browser.
3. Click inside **Startup bearer token**, press **Ctrl+V** to paste, and click **Connect**.
4. Check **Service overview**: **Mode** should show `MOCK · synthetic` (Option A) or `ONNX · inference` (Option B). Never share this password with students.

### Docker (Optional — Automated Checks)

For classroom lessons, use **Option A** or **Option B** above (`compose.yaml` expects a `Dockerfile.service` file that is not included here). If you have Docker Desktop running and want to run the built-in self-tests:

```powershell
docker compose -f .\SolariaAI\compose.tests.yaml build
docker compose -f .\SolariaAI\compose.tests.yaml run --rm ai-tests
```

---

## [Minecraft Setup]

Open a **second** PowerShell window inside your `Solaria` folder (leave the first Python window running!) and paste this to start Minecraft:

```powershell
$env:SOLARIA_STARTUP_TOKEN_FILE = "$env:LOCALAPPDATA\Solaria\startup-token.txt"
.\SolariaMC\gradlew.bat -p .\SolariaMC runClient
```

*(If Minecraft says Java 25 is missing, run these two lines first with your Java 25 folder, then run the block above:)*

```powershell
$env:JAVA_HOME = 'C:\Program Files\Eclipse Adoptium\jdk-25'
$env:Path = "$env:JAVA_HOME\bin;$env:Path"
```

### Open Your Classroom LAN World

1. Open or create a Minecraft world.
2. Press **Esc** → **Open to LAN** → set **Allow Commands: ON** → click **Start LAN World**.
3. Press **T** to open chat, paste this command, and press **Enter**:

```text
/solaria service health
```

You should see `AI service ready` (`Model loaded.` in Real AI mode, or `MOCK: Synthetic result, not real recognition.` in Practice mode).

---

## [Running a Lesson & Reviewing Scans]

### How a Student Scan Works

1. **Optional warm-up (Solaria Academy):** If you turn on the Academy (`/solaria intro enable`), students complete a 3-room Orbit Builder puzzle before **Scan a drawing** unlocks (or you can unlock everyone with `/solaria intro unlock @a`).
2. **Student scans:** Student right-clicks their **Solaria Scanner** (or runs `/solariascan`) → **Scan a drawing** → **Open camera** → **Capture** → **Submit drawing**.
3. **Both agree:** Student clicks **Yes, this is correct** in Minecraft while you approve or fix the label in the Teacher Console (**Student Scans** tab).
4. **Visit & return:** Once both say yes (`ready`), the **Build** button lights up in Minecraft. The student clicks **Build** to fly around the planet (`solariamod:<class>`), inspect its **Internal Structure** column to the east (`+X`) and **Moon Phases** gallery to the west (`-X`) on the Moon, take quizzes, and run `/solaria return` to go back to class.

### Reviewing in the `Student Scans` Tab

- Scans are grouped by player (`Player 1`, etc.) on the left. Use **Expand all** / **Collapse all** to open or close groups, or **Clear selection** on the right.
- Click a scan to see the drawing, AI guess, quality check, and top-3 predictions:
  - **To approve or fix:** Pick the right planet under **Correct classification**, choose **Approve / correct**, add an optional note (no student names), and click **Save teacher decision**.
  - **To ask for a new drawing:** Choose **Reject — request rescan**, type a short reason, and click **Save teacher decision**.
  - **If image quality failed:** Buttons are locked—tell the student to fix lighting or framing and scan again.
- **Status labels:** `waiting_student` (waiting for the student to confirm), `ready` (both agreed—student can click **Build**), `rejected` (rescan requested).
- **Memory limit:** Keeps the newest **200 scans** for **2 hours**; closing `SolariaAI` clears them.

---

## [Model Training & In-Game HUD]

Click the **Model Training** tab in the Teacher Console to show students how the AI learns or train a real model on `SolariaAI\TrainingDataset` (80 sample drawings across 10 classes).

1. Choose **Training mode**:
   - **Classroom Demo (fast preview):** Safe, fast demo for the projector. Does not change the live scanner.
   - **Real PyTorch (trains checkpoint):** Trains a real AI model (`mobilenet_v3_small` by default) and saves `best.pt`.
2. Pick **Epochs** (`1`–`30`) and click **Start Training** (click **Stop Training** anytime to cancel).
3. Switch between **Classroom View** (phase bar, **Watch the AI learn** slider + **Play** / **Follow live**, **Accuracy journey**, **Classroom dataset balance**, and 5-step drawing preview) and **Developer Diagnostics** (loss/accuracy charts, 10x10 confusion matrix, per-class scores, and mistakes).
4. **In-game Training HUD:** While training runs, students see a live status pill in the top-right corner of Minecraft (hide/show anytime with `/solariatraining hide` or `/solariatraining show`).

### Use Your Newly Trained Model in Class

After a **Real PyTorch** run finishes, paste this into PowerShell from the `Solaria` folder to convert and test your newest trained model (passing `.\SolariaAI\runs` automatically picks the latest `best.pt`, or you can pass a specific run folder or `best.pt` path):

```powershell
.\SolariaAI\.venv\Scripts\solaria-classifier.exe export .\SolariaAI\runs .\SolariaAI\runs\classroom\model.onnx
.\SolariaAI\.venv\Scripts\solaria-classifier.exe parity .\SolariaAI\runs .\SolariaAI\runs\classroom\model.onnx
```

Then press **Ctrl+C** in the Python window to stop the old service and start **Option B — Real AI Model Mode** above.

**Step by step, from no model to Option B:**

1. Start **Option A** and leave its window open.
2. Connect to the Teacher Console (see **Open the Teacher Console in Your Browser**).
3. In **Model Training**, choose **Real PyTorch (trains checkpoint)**, pick the epochs, and click **Start Training**. Wait until the run shows as completed.
4. In a **second** PowerShell window, run the `export` and `parity` commands above. `export` creates `model.onnx` and also `model.onnx.metadata.json`. Keep both files in the same folder, because the service needs the metadata file.
5. Press **Ctrl+C** in the Option A window, then start **Option B**. In the Teacher Console, **Mode** should now show `ONNX · inference`.

> **Precautions with the included dataset:** `SolariaAI\TrainingDataset` has only 8 drawings per class. Training splits each class into 5 train, 2 validation and 1 test drawing. That is enough to check that Option B works from start to finish. It is **not** enough for reliable recognition: expect low confidence and many `unknown` results on new student drawings. Fix wrong guesses in **Student Scans**. Add more drawings per class before you rely on the model in a real lesson.

---

## [Copy-Paste Minecraft Commands]

Press **T** in Minecraft, paste any command below, and press **Enter**.

**Service & status:**
```text
/solaria service health
```
```text
/solaria status
```
```text
/solaria config reload
```

**Visit any planet (`sun`, `mercury`, `venus`, `earth`, `moon`, `mars`, `jupiter`, `saturn`, `uranus`, `neptune`) & return:**
```text
/solaria visit earth
```
```text
/solaria return
```

**Solaria Academy (off by default):**
```text
/solaria intro enable
```
```text
/solaria intro disable
```
```text
/solaria intro enroll @a
```
```text
/solaria intro unlock @a
```
```text
/solaria intro rebuild
```

**Training bar & quizzes:**
```text
/solariatraining hide
```
```text
/solariatraining show
```
```text
/solaria quiz earth
```

- **Custom quizzes:** Put your own JSON file in `<minecraft-folder>\config\solariamod\quiz\<body>.json` (for example `mars.json`) and run `/solaria config reload`.
- **Mod settings:** Edit `<minecraft-folder>\config\solariamod.json` (for example set `"low_effects": true` for slower PCs or change `"teacher_permission_level": 2`) and run `/solaria config reload`.

---

## [Quick Fixes]

| Problem | What to do |
| --- | --- |
| `SERVICE_TOKEN_MISSING` | Close Minecraft and start it using the copy-paste block in **[Minecraft Setup]**. |
| `UNAUTHORIZED` | Copy your password again (`Get-Content "$env:LOCALAPPDATA\Solaria\startup-token.txt" \| Set-Clipboard`), paste it into **Startup bearer token**, and restart Minecraft from **[Minecraft Setup]**. |
| Java / Gradle error | Check that **Java 25** is installed and set `$env:JAVA_HOME` before running `gradlew.bat`. |
| `Scan a drawing` locked / `INTRO_REQUIRED` | Paste `/solaria intro unlock @a` in Minecraft chat (or have the student finish Solaria Academy). |
| `QUALITY_REJECTED` | Ask the student for brighter, even light and a clear centered photo, then scan again. |
| `REVIEW_CONFLICT` / `NOT_FOUND` | Click **Clear selection** and pick the scan again, or ask the student for a fresh scan. |
| `solaria-classifier: error: argument command: invalid choice: '...solaria-classifier.exe'` | Run `deactivate` (if a `(.venv)` prompt is shown), then retry. Or replace `.\SolariaAI\.venv\Scripts\solaria-classifier.exe` with `.\SolariaAI\.venv\Scripts\python.exe -m solaria_classifier` in the same command. |
| `No best.pt checkpoint found` or `OSError: [Errno 22]` on `<run-folder>` | Run a **Real PyTorch** training job (not **Classroom Demo**), then use `.\SolariaAI\runs` (auto-picks the newest `best.pt`) instead of a `<run-folder>` placeholder. |
| Service window stuck on `listening on 127.0.0.1:8000` | Normal — the service is running. Leave it open and use a second PowerShell window. |
| Screen looks cut off in Minecraft | Open **Options → Video Settings** and lower **GUI Scale** (1–4). |

### End of Class

1. Finish any waiting scans in **Student Scans**.
2. Click **Disconnect** in the Teacher Console and close the browser tab.
3. Click the Python PowerShell window and press **Ctrl+C** to stop `SolariaAI`.
