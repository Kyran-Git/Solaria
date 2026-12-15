# Solaria

Solaria is a Minecraft-based astronomy learning tool designed for secondary school classrooms. It bridges hands-on paper drawing with interactive 3D exploration: students draw an astronomy concept on paper, capture it with an in-game scanner item, and have a local machine-learning service clean and classify the drawing. Once both the student and teacher confirm the result, the student travels to a dedicated dimension to explore a full-scale voxel celestial body, study its internal layers, take quizzes, and return to class.

## Repository Structure

This workspace contains two companion projects that work together:

| Folder / Launcher | What it is | Where it runs |
|---|---|---|
| [`Start-Solaria.cmd`](Start-Solaria.cmd) + [`Start-Solaria.ps1`](Start-Solaria.ps1) | One-click Windows launcher that checks `.venv`, Java 25, port `8000`, offline weights, and model readiness, rotates the local startup token, starts `SolariaAI`, opens the Teacher Console, and starts `SolariaMC`. | The teacher's Windows PC. |
| [`SolariaAI/`](SolariaAI/) | Standalone Python package (`solaria_classifier`, `solaria_vision`) for dataset prep, PyTorch training, ONNX export, perspective/lighting cleaning, 7-step quality checks, ONNX Runtime inference, and a local HTTP service with a Teacher Console (`Lesson View` for `Student scans`, plus `Under the hood` for `Model training`, `How it works`, readiness, and confidence settings), backed by [`SolariaAI/TrainingDataset/`](SolariaAI/TrainingDataset/) (100 images across 10 classes). | The teacher's machine, bound to loopback (`127.0.0.1`) by default. |
| [`SolariaMC/`](SolariaMC/) | Fabric mod (`solariamod`, Minecraft Java Edition `26.1.2`, Fabric Loader `>=0.19.3`, Java `25`) providing the `solariamod:scanner` item, ceramic-slate Scanner Menu/Scanner/Quiz UIs, Windows webcam capture, chunked server relay, Solaria Academy (`solariamod:intro_hub`), `solariamod:<class>` dimensions, voxel spheres/rings, Internal Structure columns, Moon Phases gallery, Explorer advancements, Oracle Index wiki ([`SolariaMC/wiki/`](SolariaMC/wiki/)), and the live `TrainingHudOverlay`. | The teacher's machine (hosting a LAN world) and student machines (joining as clients). |

## How Solaria Works

1. **Solaria Academy (`solariamod:intro_hub`):** When enabled or enrolled by the teacher (`/solaria intro enable` or `/solaria intro enroll <players>`), students complete a 3-room Orbit Builder intro mission to unlock `Scan a drawing` (or teachers can unlock scanning directly via `/solaria intro unlock`).
2. **Draw, capture & relay:** Students sketch a Solar System body on paper, open the **Scanner Menu** (`Scan a drawing`, `Take a quiz`, and Training HUD toggle) using `solariamod:scanner` or `/solariascan`, and capture a frame with Windows webcam capture. The client uploads chunks to the Minecraft host server, which relays the image over loopback HTTP (`127.0.0.1`, Bearer-token authenticated) to `SolariaAI`.
3. **Clean & classify:** `SolariaAI` perspective-warps the page, runs 7 ordered quality checks, normalizes lighting, and runs ONNX Runtime inference (`mobilenet_v3_small` default backbone, 10 classes, `0.60` default confidence threshold adjustable from `0.30` to `0.90` in `0.05` steps, so predictions below threshold return `unknown`). Model readiness is reported in three tiers (`Not ready`, `Experimental`, and `Ready`, requiring `>= 60%` accuracy on `>= 50` unseen test drawings for `Ready`). When running in `--mock` (Demo) mode without a ready model, the Teacher Console and Scanner UI display explicit `"Demo mode: Synthetic result, not real recognition."` / `"Synthetic result, not real recognition"` warning banners.
4. **Dual confirmation & teacher authority:** The student confirms the prediction (`Yes, this is correct`), while the teacher reviews, approves, or overrides scans in the Teacher Console (`Student scans` tab). The host polls and acknowledges the review state (`Ready`), and the student clicks **Build** to travel.
5. **Explore in 3D, learn & return:** Travel places the student in Creative flight inside `solariamod:<class>` around a full-scale voxel sphere (with ring systems on Saturn, Uranus, and Neptune). Each body features a labeled **Internal Structure** stratigraphic column to the east (`+X`), and `solariamod:moon` adds an 8-sphere **Moon Phases** gallery to the west (`-X`). Students track visited bodies out of 10 on their **Star Chart** (`/solaria intro chart`), earn **Explorer** advancements, read the **Oracle Index** in-game astronomy wiki, complete **In-game Quizzes** (10 body banks of 12 questions each, 8-question sessions, teacher-overridable via config), and run `/solaria return` to restore their saved lesson location and game mode.

## Model Training Visualization

`SolariaAI` and `SolariaMC` also surface the classifier training process directly to the classroom:

- **Teacher Console (`Under the hood` -> `Model training`):** Supports **`Classroom Demo`** (PyTorch-free simulated learning curves) and **`Real PyTorch`** training jobs (epoch presets `5`, `10`, `20`, `30`, `50`, `100`, with `batch_size=8`, `learning_rate=1e-3`, `fine_tune_learning_rate=1e-4`, `warmup_epochs=2`, and early stopping enabled by default) over `/v1/training/*` endpoints (defined in [`training_v1.schema.json`](SolariaAI/docs/schemas/training_v1.schema.json)).
- **Two views:** **`Classroom View`** (phase stepper, epoch scrubber/playback, tracked sample thumbnails, accuracy journey, dataset balance, and 5-step pipeline/augmentation showcase) and **`Developer Diagnostics`** (loss/accuracy/F1 charts, interactive 10x10 confusion matrix, coverage vs. accuracy, per-class metrics, misclassified samples, and hyperparameters).
- **Sample dataset:** [`SolariaAI/TrainingDataset/`](SolariaAI/TrainingDataset/) contains 100 drawings across 10 per-class folders (10 per class).
- **In-game Training HUD:** On the host, `HostTrainingPoller` polls `/v1/training/status` and pushes updates to clients, where `TrainingHudOverlay` renders a live top-right status pill during training (toggleable from the Scanner Menu or `/solariatraining hide|show`).

## Core Design Goals & Principles

- **Strict AI boundary:** `SolariaMC` never embeds ML models or inference libraries. `SolariaAI` runs as an independent local process on the teacher's machine, authenticated with a startup Bearer token (`SOLARIA_STARTUP_TOKEN` / `SOLARIA_STARTUP_TOKEN_FILE`) over loopback HTTP.
- **Aligned class contract:** Ten lowercase astronomy classes (`earth`, `moon`, `mercury`, `venus`, `mars`, `jupiter`, `saturn`, `uranus`, `neptune`, and `sun`) are shared identically between `SolariaAI` model metadata and `SolariaMC` dimensions (`solariamod:<class>`), alongside the `solariamod:intro_hub` Academy dimension.
- **Teacher authority & safety:** Quality checks gate unusable captures, low-confidence predictions fall back to `unknown`, `--mock` mode surfaces explicit synthetic-result warnings, and teacher approvals or overrides in the Teacher Console always take precedence.
- **Classroom privacy:** All webcam capture, inference, and training stay on the local classroom network and the teacher's machine with no cloud services or external uploads, using pseudonymous participant codes and request IDs in place of student usernames.

## Documentation

| Document / Folder | Purpose |
|---|---|
| [`SolariaAI/TEACHER_GUIDE.md`](SolariaAI/TEACHER_GUIDE.md) | Teacher-first guide split into First-Time Online Setup, Before Class (`Start-Solaria.cmd`), During Class Quick Card, and After Class / Training. |
| [`SolariaAI/STUDENT_GUIDE.md`](SolariaAI/STUDENT_GUIDE.md) | Student guide for drawing, scanning, and in-game exploration. |
| [`SolariaAI/DEVELOPER_GUIDE.md`](SolariaAI/DEVELOPER_GUIDE.md) | Developer CLI reference (`train`, `export`, `parity`, `cache-weights`, `audit-dataset`, `eval-writers`, `compare-gap`), Docker test runner, and HTTP/JSON schema details. |
| [`SolariaAI/COLLECTION_HANDOUT.md`](SolariaAI/COLLECTION_HANDOUT.md) | Printable 1-page drawing collection handout for participant/student drawing capture. |
| [`SolariaAI/docs/schemas/`](SolariaAI/docs/schemas/) | JSON schemas for the HTTP API and model contracts, including [`runtime_v1.schema.json`](SolariaAI/docs/schemas/runtime_v1.schema.json) and [`training_v1.schema.json`](SolariaAI/docs/schemas/training_v1.schema.json). |
| [`SolariaMC/wiki/`](SolariaMC/wiki/) | Oracle Index in-game astronomy wiki pages and internal-structure diagrams ([`_homepage.mdx`](SolariaMC/wiki/_homepage.mdx)). |
