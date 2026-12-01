# Solaria: Student Guide

Use this guide on your student computer. Your teacher runs the AI service, the classroom world, and scan approvals—you do **not** need the teacher's token, Docker, or Teacher Console.

## [Before You Start]

- Join the Minecraft world or server your teacher shares using the Solaria modpack.
- Plug in a webcam (**Windows 10/11**) and close any other apps using it.
- Draw clearly on plain, flat paper in good lighting, filling most of the page. Keep faces, names, and school info out of view.
- Wait for your teacher to confirm the host and AI service are ready.

## [Solaria Academy (If Enabled)]

If your teacher turned on **Solaria Academy** (`solariamod:intro_hub`), **Scan a drawing** is locked until you finish the 3-room **Orbit Builder** mission (or your teacher unlocks you):

1. **West Room (Inner Worlds):** Place Mercury, Venus, Earth, and Mars.
2. **North Room (Outer + Moon):** Place Jupiter, Saturn, Uranus, Neptune, and the Moon.
3. **East Room (Ringed Giants):** Press **START** first, then place the 4 giant clues before time runs out (`-10s` per wrong guess).
4. **Finish:** Collect your **Solaria Scanner** (`solariamod:scanner`) at the green **SCANNER** depot, then press the cyan **EXIT** button.

Academy commands: `/solaria intro status`, `/solaria intro join`, `/solaria intro leave`, `/solaria intro scanner`, `/solaria intro chart`.

## [Scanning a Drawing]

Right-click **Solaria Scanner** or run `/solariascan` to open the **Scanner Menu** (`Scan a drawing`, `Take a quiz`, `Close`), then choose **Scan a drawing**:

1. **Open camera:** Turns on video-only preview (no audio, no saved files). If Windows blocks access, click **Camera settings**, enable camera permissions, and return.
2. **Capture:** Freezes the frame and turns the camera off. Nothing is uploaded yet. Press **Retry / new scan** if it looks blurry or dark.
3. **Submit drawing:** Sends the photo through the Minecraft host for cleaning and classification.
4. **Check result:** If your teacher is in demo `--mock` mode, you will see **"Synthetic result, not real recognition"** (predictions default to `earth` unless a test scenario is set).
5. **Confirm & wait:** Press **Yes, this is correct** (re-confirm if your teacher updates the label).
6. **Build:** When the **Approved** chip lights up (`"Both approvals recorded. Select Build to continue."`), click **Build** to teleport to that body.

Pressing **Close** or `Esc` turns off the camera and cancels your active scan.

## [Exploring Planets & Returning]

Once **Build** teleports you to `solariamod:<class>` in Creative flight (bodies are not to scale):

- **Fly around:** Inspect the 3D voxel body (and planetary rings on Saturn, Uranus, and Neptune).
- **Internal Structure (`+X`):** Fly **east (`+X`)** to read the labeled layer column.
- **Moon Phases (`-X`):** Inside `solariamod:moon`, fly **west (`-X`)** to visit the 8-sphere Moon Phases gallery.
- **Progress:** Each visit updates your **Star Chart** (`/solaria intro chart`, out of 10) and **Explorer** advancements.
- **Return to class:** Run `/solaria return` anytime to go back to your exact saved lesson spot and game mode.

## [Quizzes, Wiki & Training HUD]

- **Quizzes:** Choose **Take a quiz** in the Scanner Menu or run `/solaria quiz <body>` (8 questions across 4 types; personal bests are saved).
- **In-game Wiki:** Open the **Oracle Index** viewer to read astronomy pages and layer diagrams.
- **AI Training HUD:** When your teacher trains a model, a live status pill appears in the top-right corner. Toggle it with `/solariatraining hide`, `/solariatraining show`, or **Hide HUD** / **Show HUD** in the Scanner Menu.

## [Quick Fixes]

| Problem | What to do |
| --- | --- |
| Camera will not open | Plug in webcam, close other camera apps, click **Camera settings**, then **Retry / new scan**. |
| Unsupported camera | Built-in webcam capture supports Windows 10/11 only; ask your teacher. |
| Rejected photo (`too_dark`, `too_bright`, `no_drawing_found`, `low_contrast`, `drawing_too_small`, `drawing_off_centre`, `too_blurry`) | Use brighter light, darker lines on light paper, center the drawing, hold steady, and **Retry / new scan**. |
| `SERVICE_TOKEN_MISSING` or `UNAUTHORIZED` | Tell your teacher the code (host credential issue—never ask for the teacher's token). |
| Unavailable, timeout, or scan vanished after restart | Tell your teacher and wait before scanning again (reviews stay in memory up to 200 scans / 2 hours). |
| Waiting for teacher approval | Keep the scanner open until **Approved** lights up, or ask your teacher to review. |

**Privacy:** Capture is video-only with no audio and no files saved on your PC; classroom scans are held temporarily in memory (max 200 scans / 2 hours) and are not auto-saved for training. Close the scanner when finished, confirm your webcam light is off, and run `/solaria return` to rejoin class.
