# Solaria: Student Guide

Use this guide on your student computer. Your teacher runs the AI service, the classroom world, and scan approvals. You do **not** need the teacher's startup token, Docker commands, or Teacher Console.

## 1. Get ready

- Use the Minecraft installation and Solaria mod setup provided by your teacher, and join the world or server they share with you.
- The built-in webcam capture supports **Windows 10/11**. Plug in your webcam and close any other apps using it.
- Draw your astronomy object clearly on a light, flat sheet of paper. Keep your face, name, school details, and other personal information out of the camera view.
- Use good lighting, avoid shadows or glare, and let your drawing fill most of the frame.
- Wait until your teacher tells you the host and AI service are ready. Students always connect through Minecraft, never directly to the teacher's web console.

## 2. Solaria Academy (if enabled by your teacher)

If your teacher turned on **Solaria Academy** (`solariamod:intro_hub`) or enrolled you in it, **Scan a drawing** is locked until you finish the 3-room **Orbit Builder** mission (or your teacher unlocks you):

1. **West Room — Inner Worlds:** Pick up and place the Mercury, Venus, Earth, and Mars cores.
2. **North Room — Outer + Moon:** Place the Jupiter, Saturn, Uranus, Neptune, and Moon cores.
3. **East Room — Ringed Giants (timed challenge):** Press **START** first, then place the 4 giant-planet clue cores before time runs out (wrong guesses take 10 seconds off the timer).
4. **Finish:** Return to the central hub's green **SCANNER** depot to collect your **Solaria Scanner** (`solariamod:scanner`), then use the cyan **EXIT** button (or `/solaria intro leave`) to return to class.

Useful Academy commands:

- `/solaria intro status` — check whether the Academy is enabled, your Orbit Builder progress, and whether scanning is unlocked.
- `/solaria intro join` — enter Solaria Academy.
- `/solaria intro leave` — leave Solaria Academy once the mission is complete and return to your lesson spot.
- `/solaria intro scanner` — receive a **Solaria Scanner** item if you already unlocked it.
- `/solaria intro chart` — check how many of the 10 celestial bodies you have visited on your **Star Chart**.

## 3. Open the Scanner Menu

Right-click the **Solaria Scanner** item (`solariamod:scanner`) or run:

```text
/solariascan
```

This opens the **Scanner Menu**, where you can choose:

- **Scan a drawing** — opens the webcam scanner (locked if you still need to finish Solaria Academy).
- **Take a quiz** — opens the 10-body quiz picker.
- **Close** — closes the menu.

When AI training is running or finished recently, the menu also shows a live training status chip and a **Hide HUD** / **Show HUD** button. Opening the Scanner Menu or the scanner screen does **not** turn on your camera. If text or buttons look clipped, enlarge your Minecraft window or ask your teacher about GUI Scale.

## 4. Preview and capture your drawing

Inside the scanner screen:

1. Press **Open camera**. Capture is video-only; no microphone or audio is ever used.
2. If Windows blocks camera access, press **Camera settings** to open Windows Privacy settings, turn on **Camera access** and **Let desktop apps access your camera**, then return to Minecraft (access is rechecked automatically). Ask your teacher or IT admin if school settings are locked.
3. Hold your drawing flat in the viewfinder so it fills most of the box.
4. Press **Capture**. This freezes the still frame and turns the camera off.
5. Check the captured photo. If it looks blurry, dark, or cropped, press **Retry / new scan** and then **Open camera** to try again.

Your preview and captured photo stay only on your computer until you press **Submit drawing**. Capturing alone does not upload anything.

## 5. Submit, confirm, and travel

1. Press **Submit drawing** when you are happy with the captured photo. Minecraft sends it through your teacher's host server to `SolariaAI` for cleaning, quality checks, and classification.
2. Wait for the classification result without clicking repeatedly.
3. Check the predicted object and confidence score:
   - **Mock mode:** If your teacher is running the demo `--mock` service without a trained model, the scanner displays a **"Synthetic result, not real recognition"** warning banner (and `Mock` in the header). In mock mode, predictions default to `earth` unless your teacher configured a specific test scenario—it checks the connection rather than recognizing your actual drawing.
4. If the prediction matches your drawing, press **Yes, this is correct** (the button updates to **Agreement recorded**).
5. Wait for your teacher to review and approve your scan in the Teacher Console:
   - If your teacher changes the label to match your drawing, check the updated label and press **Yes, this is correct** again if you agree.
   - If the photo failed quality checks or your teacher asks for another photo, press **Retry / new scan** (or **Retry scan** when shown).
6. Once both you and your teacher have approved (the **Approved** chip lights up and you see `"Both approvals recorded. Select Build to continue."`), press **Build** to teleport into that object's dimension (`solariamod:<class>`) in Creative flight.

Pressing **Close** or `Esc` turns off the camera and cancels your active scan in Minecraft. If you close or disconnect after submitting, ask your teacher whether to scan again.

## 6. Explore, take quizzes, and return

### Exploring planet dimensions (`solariamod:<class>`)

When **Build** teleports you to a celestial body dimension (`sun`, `mercury`, `venus`, `earth`, `moon`, `mars`, `jupiter`, `saturn`, `uranus`, or `neptune`):

- **Fly around in Creative mode:** Explore the 3D voxel body (including planetary rings on **Saturn**, **Uranus**, and **Neptune**). Note that bodies are not shown to real-world scale.
- **Internal Structure (`+X`):** Fly **east (`+X`)** from the celestial body to read its labeled **Internal Structure** layer column.
- **Moon Phases gallery (`-X` in `solariamod:moon`):** Inside the Moon dimension, fly **west (`-X`)** to visit the 8-sphere **Moon Phases** gallery.
- **Star Chart & Explorer advancements:** Visiting each dimension marks it on your **Star Chart** (`/solaria intro chart`, out of 10 bodies) and unlocks **Explorer** advancements.
- **Return to class:** Run `/solaria return` at any time to go back to your exact saved lesson position and original game mode.

### In-game Quizzes

Open **Scanner Menu** -> **Take a quiz** (and choose any of the 10 bodies), or run:

```text
/solaria quiz <body>
```

For example, `/solaria quiz mars`. Each quiz gives an **8-question** session (drawn from 10 body question banks) using 4 question types: multiple choice, true/false, ordering, and matching. Your personal best score for each body is saved automatically.

### Oracle Index wiki & AI Training HUD

- **Oracle Index:** You can read astronomy background pages and internal-structure diagrams directly in game through the **Oracle Index** viewer.
- **AI Training HUD:** When your teacher runs a model training session in the Teacher Console, a small **AI Training HUD** pill appears in the top-right corner of your screen so you can watch live training progress. Hide or show it anytime with `/solariatraining hide`, `/solariatraining show`, or the **Hide HUD** / **Show HUD** button in the Scanner Menu.

## 7. If something goes wrong

| What you see | What to do |
| --- | --- |
| Camera will not open | Plug in the webcam, close other camera apps, press **Camera settings** to check Windows permissions, then try **Retry / new scan**. Ask your teacher if it still fails. |
| Unsupported camera backend | Built-in webcam capture supports Windows 10/11 only. Ask your teacher for a supported setup. |
| Rejected photo (`too_dark`, `too_bright`, `no_drawing_found`, `low_contrast`, `drawing_too_small`, `drawing_off_centre`, `too_blurry`) | Improve lighting, use darker lines on plain light paper, center the drawing so it fills most of the frame, hold steady, and try **Retry / new scan**. |
| `SERVICE_TOKEN_MISSING` or `UNAUTHORIZED` | Report the exact code to your teacher. This is a host credential issue, not a student camera issue—never ask for or enter the teacher's token. |
| Service unavailable, timeout, or queue full | Let your teacher know, wait for them to check the service, and retry once they say it is ready. |
| Waiting for teacher approval | Keep the scanner screen open until your teacher approves or updates the label so **Build** unlocks. |
| Scan disappeared after a restart | Reviews are kept only temporarily in memory on the teacher's computer. Ask your teacher before scanning again. |
| Prediction shows `Mock` / `"Synthetic result, not real recognition"` | Your teacher is running `--mock` mode (default label `earth` unless a test scenario is set). Ask your teacher if a trained model should be loaded instead. |

If a failure code appears, tell your teacher the exact code and step where it stopped. Never share screenshots containing private teacher details.

## 8. Privacy and finishing

- **Video only, no local files:** Webcam capture records video frames only (no microphone/audio) and never saves image files on your student computer.
- **Temporary in-memory reviews:** Submitted drawings go only to your teacher's local service, which keeps at most **200 scans** in memory for up to **2 hours** (not a permanent collection).
- **No automatic training capture:** Classroom scans are not automatically added to a training dataset.
- **Finishing up:** Close the scanner screen when done and check that your webcam light is off (tell your teacher if it stays on). Use `/solaria return` to go back to your saved lesson spot when you finish exploring a celestial body.

**Quick checklist:** join your teacher's world -> finish Solaria Academy if enrolled -> `/solariascan` -> **Scan a drawing** -> **Open camera** -> **Capture** -> **Submit drawing** -> **Yes, this is correct** -> wait for **Approved** -> **Build** -> explore (`+X` Internal Structure, `-X` Moon Phases on the Moon) -> `/solaria quiz <body>` -> `/solaria return`.
