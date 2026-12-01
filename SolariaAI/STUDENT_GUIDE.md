# Solaria: Student Guide

Use this guide on your student computer. Your teacher handles all the setup and scan approvals.

**How to use any command below:** in Minecraft, press **`T`** to open chat, paste the command, and press **`Enter`**.

## [Before You Start]

1. Open Minecraft with the setup your teacher gave you and join their classroom world.
2. Plug in a webcam (**Windows 10/11**) and close any other apps using the camera.
3. Draw your planet, moon, or Sun clearly on plain white paper in bright light. Keep faces, names, and school info out of view.
4. Wait until your teacher says the class is ready to scan.

## [Solaria Academy (If Turned On)]

If **Scan a drawing** is locked when you start, your teacher turned on **Solaria Academy**. Finish the 3 short puzzle rooms to unlock your scanner (or ask your teacher to unlock you):

1. **West Room (Inner Worlds):** Pick up and place Mercury, Venus, Earth, and Mars.
2. **North Room (Outer + Moon):** Place Jupiter, Saturn, Uranus, Neptune, and the Moon.
3. **East Room (Ringed Giants):** Press **START** first, then place the 4 giant planets before the timer runs out (wrong guesses take 10 seconds off).
4. **Finish:** Go back to the middle room, click the green **SCANNER** button, then click the cyan **EXIT** button to return to class.

Copy-paste Academy commands if you need them:

```text
/solaria intro status
```

```text
/solaria intro join
```

```text
/solaria intro leave
```

```text
/solaria intro scanner
```

```text
/solaria intro chart
```

## [Scanning a Drawing]

Right-click the **Solaria Scanner** item in your hand, or paste this into chat:

```text
/solariascan
```

This opens the **Scanner Menu** (**Scan a drawing**, **Take a quiz**, **Close**). Click **Scan a drawing**, then follow each button:

1. Click **Open camera** (video only—no microphone, and nothing is saved). If Windows blocks the camera, click **Camera settings**, turn camera access on, and return to Minecraft.
2. Hold your drawing flat so it fills the box, then click **Capture**. Nothing is sent yet. If it looks blurry or dark, click **Retry / new scan**.
3. Click **Submit drawing** to send the picture to your teacher.
4. Check the result. If you see **"Synthetic result, not real recognition"**, your teacher is running practice mode (it defaults to `earth` unless they picked a test example).
5. If the name matches your drawing, click **Yes, this is correct** (click it again if your teacher changes the label).
6. Wait for your teacher to approve. When **Approved** lights up, click **Build** to fly straight to your planet!

Click **Close** or press `Esc` anytime to turn off the camera and cancel the scan.

## [Exploring Planets & Coming Back]

After clicking **Build**, you appear in your planet world (`solariamod:<class>`) in Creative flight:

- **Fly around:** Double-tap `Space` to fly around the 3D planet (Saturn, Uranus, and Neptune have rings; sizes are not to real scale).
- **See inside layers:** Fly **East (`+X`)** to read the labeled **Internal Structure** tower.
- **See Moon Phases:** On the Moon, fly **West (`-X`)** to visit the 8 **Moon Phases**.
- **Track your progress:** Check how many of the 10 worlds you have visited with `/solaria intro chart`.

When you are ready to go back to your exact seat in class, paste this into chat:

```text
/solaria return
```

## [Quizzes, Wiki & Training Bar]

- **Take a quiz:** Open `/solariascan` and click **Take a quiz**, or copy-paste a quiz command and replace `earth` with any name from the list below (8 questions, best score saved):

```text
/solaria quiz earth
```

Valid names: `sun`, `mercury`, `venus`, `earth`, `moon`, `mars`, `jupiter`, `saturn`, `uranus`, `neptune`.

- **Read the Astronomy Wiki:** Open the **Oracle Index** viewer in Minecraft to read planet facts and inside-layer diagrams.
- **Hide or show the AI Training Bar:** When your teacher trains the AI, a small progress bar appears in the top-right corner. You can toggle it with **Hide HUD** / **Show HUD** in the Scanner Menu, or paste one of these:

```text
/solariatraining hide
```

```text
/solariatraining show
```

## [Quick Fixes]

| What happened | What to do |
| --- | --- |
| Camera will not open | Plug in your webcam, close other camera apps, click **Camera settings**, then **Retry / new scan**. |
| Camera not supported | Built-in webcam capture works on Windows 10/11 only; ask your teacher for help. |
| Photo rejected (`too_dark`, `too_bright`, `no_drawing_found`, `low_contrast`, `drawing_too_small`, `drawing_off_centre`, `too_blurry`) | Use brighter light, darker lines on white paper, center the drawing, hold steady, and click **Retry / new scan**. |
| `SERVICE_TOKEN_MISSING` or `UNAUTHORIZED` | Show the code to your teacher (never ask for or type the teacher's password/token). |
| Waiting, timeout, or scan disappeared | Tell your teacher and wait—scans stay in memory only briefly (up to 200 scans / 2 hours). |
| Waiting for teacher approval | Leave the scanner screen open until **Approved** lights up, or ask your teacher to check. |

**Privacy:** No sound is recorded and no photos are saved on your computer. Your teacher's computer holds scans only temporarily in memory (up to 200 scans / 2 hours) and does not auto-save them for training. Close the scanner when done, check that your camera light is off, and run `/solaria return` to rejoin class.
