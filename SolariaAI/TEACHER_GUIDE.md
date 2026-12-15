# Solaria Teacher Guide

Run **Solaria** on your Windows PC. Students join your Minecraft LAN world. Only your computer needs Python, the AI service, and the private startup password.

Give students [STUDENT_GUIDE.md](STUDENT_GUIDE.md), not this guide. For command-line tools, Docker tests, or JSON schemas, see [DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md).

---

## 1. First-Time Online Setup (Do Once Before Entering an Offline Classroom)

Complete these steps once while your Windows PC has internet access. After this, classroom lessons run completely offline.

1. Make sure **Python 3.10+** and **Java 25** (for example Eclipse Adoptium JDK 25) are installed on your PC.
2. Open PowerShell inside your main `Solaria` folder (right-click the folder and choose **Open in Terminal**) and install the Python environment:

```powershell
python -m venv .\SolariaAI\.venv
.\SolariaAI\.venv\Scripts\python.exe -m pip install --upgrade pip
.\SolariaAI\.venv\Scripts\python.exe -m pip install -e ".\SolariaAI[service,export]"
```

3. Cache the pretrained `mobilenet_v3_small` weights offline so Real PyTorch training never needs internet in class:

```powershell
.\SolariaAI\.venv\Scripts\solaria-classifier.exe cache-weights --backbone mobilenet_v3_small
```

4. Warm up Minecraft's build cache once while online so offline launch works without Wi-Fi:

```powershell
.\SolariaMC\gradlew.bat -p .\SolariaMC --refresh-dependencies
```

> **About the included sample drawings:** `SolariaAI\TrainingDataset` has **100** sample drawings (**10** per Solar System body, split into 70 learn, 20 check, and 10 test drawings). That sample set is enough to test the workflow, not enough for reliable classroom recognition. Expect a model trained only on those 100 drawings to be rated **Not ready** or **Experimental** until you collect more drawings (see [COLLECTION_HANDOUT.md](COLLECTION_HANDOUT.md)) and reach at least **60%** accuracy on **50 or more** unseen test drawings.

---

## 2. Before Class (5 Minutes, Offline)

1. Double-click **`Start-Solaria.cmd`** in your main `Solaria` folder.
2. Follow the launcher check:
   - The launcher checks Python, Java 25, offline weights, port `8000`, and whether `SolariaAI\runs\classroom\model.onnx` exists.
   - It rotates a fresh private password in `%LOCALAPPDATA%\Solaria\startup-token.txt`, copies it to your clipboard (auto-clearing after 60 seconds if unchanged), and opens `http://127.0.0.1:8000/`.
   - **Choosing a mode:** If no model exists or its readiness tier is **Not ready**, choose **Demo mode** (`Demo mode: Synthetic result, not real recognition.`). If its tier is **Experimental**, you can use it and should expect to correct many scans. If its tier is **Ready**, AI suggestions are usually right and you still review every scan.
3. In your browser (`http://127.0.0.1:8000/`):
   - Click inside **Startup bearer token** on the sign-in card (or click **Not connected** -> **Connect**), press **Ctrl+V**, and click **Connect**.
   - Keep the Teacher Console maximized in a `1920x1080` window behind Minecraft (or on your teacher screen only). **Never project the Teacher Console or your token to students.**
4. Wait for Minecraft to open from the launcher, then open or create a classroom world:
   - Press **Esc** -> **Open to LAN** -> set **Allow Commands: ON** -> click **Start LAN World**.
   - Press **T** to open chat, type `/solaria service health`, and press **Enter**. You should see `AI service ready`.
5. Keep the `Start-Solaria` terminal window open until class ends. Closing it stops `SolariaAI` and clears pending scans.

---

## 3. During Class Quick Card

### How a Student Scan Works

1. **Optional warm-up (Solaria Academy):** If you turn on the Academy (`/solaria intro enable`), students finish a 3-room Orbit Builder puzzle before **Scan a drawing** unlocks, or you can unlock everyone with `/solaria intro unlock @a`.
2. **Student scans:** The student right-clicks **Solaria Scanner** (or runs `/solariascan`) -> **Scan a drawing** -> **Open camera** -> **Capture** -> **Submit drawing**.
3. **Both agree:** The student clicks **Yes, this is correct** in Minecraft while you approve, correct, or reject in the Teacher Console (**Student scans** tab).
4. **Visit & return:** Once both agree (`ready`), **Build** lights up in Minecraft. The student clicks **Build** to fly around the 3D body (`solariamod:<class>`), inspect its **Internal Structure** column to the east (`+X`) and **Moon Phases** gallery to the west (`-X` on the Moon), take quizzes, and run `/solaria return` to go back to class.

### Reviewing in the `Student scans` Tab

- Scans are grouped by player (`Player 1`, etc.) on the left. Use **Expand all** / **Collapse all** to open or close groups, or **Clear selection** on the right.
- Click a scan to inspect the cleaned drawing, AI suggestion, image quality check, and top-3 predictions:
  - **To approve or fix:** Pick the correct Solar System body under **Correct classification**, choose **Approve / correct**, add an optional note (no student names), and click **Save teacher decision**.
  - **To ask for a new drawing:** Choose **Reject** (request rescan), type a short reason, and click **Save teacher decision**.
  - **If image quality failed:** Approval buttons stay locked. Tell the student to fix lighting or framing and scan again.
- **Demo mode banner:** When running in Demo mode, the console displays `"Demo mode: Synthetic result, not real recognition."` because answers are synthetic placeholders.
- **Memory retention:** Up to **200 scans** stay in memory for **2 hours** from receipt. Restarting `SolariaAI` clears them.

### Adjusting AI Caution (`Under the hood`)

- If you are using a real ONNX model and too many valid drawings return `unknown` (or too many wrong guesses get accepted), open **Under the hood** and adjust **How careful should the AI be?** (`30%` to `90%` in `5%` steps, default `60%`). Changes apply to new scans during the current session.

### Copy-Paste Minecraft Commands

Press **T** in Minecraft, paste a command below, and press **Enter**.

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

**Visit any body (`sun`, `mercury`, `venus`, `earth`, `moon`, `mars`, `jupiter`, `saturn`, `uranus`, `neptune`) & return:**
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

### Quick Fixes

| Problem | What to do |
| --- | --- |
| `SERVICE_TOKEN_MISSING` | Close Minecraft and start both apps together with `Start-Solaria.cmd`. |
| `UNAUTHORIZED` | Close any old Solaria window, re-run `Start-Solaria.cmd`, and paste the new password into the Teacher Console. |
| Port `8000` already in use | An older `SolariaAI` window is still running. Close it first, then run `Start-Solaria.cmd`. |
| Java 25 not found | Install Eclipse Adoptium JDK 25 (or set `JAVA_HOME`), then re-run `Start-Solaria.cmd`. |
| `Scan a drawing` locked / `INTRO_REQUIRED` | Paste `/solaria intro unlock @a` in Minecraft chat (or have the student finish Solaria Academy). |
| `QUALITY_REJECTED` | Ask the student for brighter, even light and a clear centered photo, then scan again. |
| `REVIEW_CONFLICT` / `NOT_FOUND` | Click **Clear selection** and pick the scan again, or ask the student for a fresh scan. |
| Screen looks cut off in Minecraft | Open **Options -> Video Settings** and lower **GUI Scale** (1 to 4). |

---

## 4. After Class & Optional Training

### End of Class

1. Finish any waiting scans in **Student scans**.
2. Click **Disconnect** in the Teacher Console and close the browser tab.
3. Exit Minecraft, then press **Ctrl+C** (or close) the `Start-Solaria` window to stop `SolariaAI`.

### Optional Training & Readiness Tiers (`Under the hood`)

Do real model training outside live lesson time so CPU and memory stay free for Minecraft.

1. Open **Under the hood** -> **Model training** in the Teacher Console.
2. Pick **Training mode**:
   - **Classroom Demo (fast preview):** Safe simulated preview for demonstrating how training works. Does not change the live scanner.
   - **Real PyTorch (trains checkpoint):** Trains a real model (`mobilenet_v3_small` by default, using your cached offline weights). Locked if student scans are active or arrived in the last 10 minutes.
3. Pick an epoch preset (**`5`**, **`10`**, **`20`**, **`30`**, **`50`**, **`100`**). Presets **`50`** and **`100`** are marked **not during class** because longer runs take more time and memory. Early stopping is on by default so training stops automatically once validation stops improving.
4. Check the resulting **Readiness tier** (computed from the held-out test drawings):
   - **Not ready:** Demo mode, missing test score, or below `20%` test accuracy. Use Demo mode or review every scan yourself.
   - **Experimental:** `20%` to `59%` test accuracy, or fewer than `50` unseen test drawings. Expect to correct many scans.
   - **Ready:** Real ONNX model scoring `60%` or higher on `50` or more unseen test drawings. Suggestions are usually right, and you still review every scan.
5. To promote a completed run to `SolariaAI\runs\classroom\model.onnx`, export it using [DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md) (or the console export button) and restart `Start-Solaria.cmd` before your next class.
