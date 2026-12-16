<p align="center">
  🚀 <strong><a href="https://mrkuenning.github.io">Explore more apps &amp; tools in the MrKuenning App Portfolio →</a></strong>
</p>

# AI Face Tagger

<p align="center">
  <img src="app/icon.png" alt="AI Face Tagger Logo" width="128" />
</p>

A desktop photo-organizing app that automatically detects faces, groups similar people together, and saves face tags directly into your photos for anyone managing a large personal photo library.

<p align="center">
  <img src="https://img.shields.io/badge/Version-v1.1-blue?style=flat" alt="Version v1.1" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/UI-PyQt6-41CD52?style=flat&logo=qt&logoColor=white" alt="PyQt6" />
  <img src="https://img.shields.io/badge/Engine-InsightFace-orange?style=flat" alt="InsightFace" />
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey?style=flat" alt="Windows | macOS | Linux" />
</p>

---

<!-- TODO: Add screenshot of the main app UI -->

---

## Key Features

- **Automatic Face Detection & Grouping:** Scans your photo folders, finds faces, and groups unnamed faces of the same person together so you can tag dozens of photos at once.
- **Smart People Suggestions:** Learns what each person looks like as you tag them and suggests matching faces across your library with a live confidence slider.
- **Interactive Full-Photo Tagger:** Open any photo to see color-coded boxes around every face, zoom and pan around group shots, or draw a box manually if a face was missed.
- **Browse by Person or by Folder:** Switch between a Picasa-style People sidebar and a full folder tree with filters to quickly find untagged or partially tagged photos.
- **Safe, Standard Photo Tagging:** Saves people's names directly into your photo files so other photo apps can read them, while keeping your original photo dates and other tags intact.
- **Fast on GPU, Smooth on CPU:** Supports graphics-card acceleration for large libraries, while still running decently on CPU-only computers.

<p align="center">
  <img src="https://github.com/user-attachments/assets/31c6cd27-03c6-4429-b518-0d3b28a054c4" alt="People Manager showing confirmed faces and suggested matches" width="860" />
  <br />
  <em>Person view displaying confirmed tags alongside suggested photo matches.</em>
</p>

---

## Quick Start

### Prebuilt Release (Windows)
1. Download **`AI Face Tagger.exe`** from the [GitHub Releases](https://github.com/MrKuenning/AI-Face-Tagger/releases/) page.
2. Double-click **`AI Face Tagger.exe`** to launch the app (no Python installation required).
3. *(Optional)* To save tags back into your photo files, install **ExifTool** when prompted inside the app (or via `winget install --id OliverBetz.ExifTool -e`).

<details>
<summary>Install and Run from Source</summary>

#### Prerequisites
- **Python 3.10+**
- **ExifTool** (required to write face tags back to photo files; reading existing tags works without it):
  - **Windows:** `winget install --id OliverBetz.ExifTool -e` *(or accept the automatic in-app prompt)*
  - **macOS:** `brew install exiftool`
  - **Linux (Debian/Ubuntu):** `sudo apt install libimage-exiftool-perl`
- **Hardware / GPU Notes:** Works on **CPU-only** systems out of the box. For faster scanning on large libraries, **NVIDIA CUDA 13** (RTX 50-series / Blackwell), **NVIDIA CUDA 12**, and **Windows DirectML** are supported with automatic CPU fallback.

#### Windows
1. Clone or download this repository.
2. Double-click **`Install (Windows).bat`** (creates `.venv`, installs dependencies, lets you choose CUDA 13 / CUDA 12 / DirectML / CPU, and offers to install ExifTool via `winget`).
3. Double-click **`Run (Windows).bat`** to launch the app.
4. *(Optional)* Double-click **`releases\build_exe.bat`** to package a standalone Windows executable in `releases\AI Face Tagger.exe`.

#### macOS & Linux
```bash
chmod +x "Install (Linux & macOS).sh" "Run (Linux & macOS).sh"
./"Install (Linux & macOS).sh"
./"Run (Linux & macOS).sh"
```

</details>

---

## Usage Guide

### 1. Add Your Photo Folders
Open the **Photo Library Folders** dialog to attach permanent photo folders or run a one-time **Quick Scan** (drag-and-drop is also supported). You can add wildcard **Exclude** patterns (pre-filled with common cache/thumbnail folders like `@eaDir`, `.thumbnails`, and `.cache`) and force-rescan a single folder without re-scanning your entire library.

<p align="center">
  <img src="https://github.com/user-attachments/assets/963edf32-0abf-4bfc-b9fd-34eb32d70df4" alt="Photo Library Folders and Exclusions dialog" width="560" />
  <br />
  <em>Folder manager for adding photo sources, forcing single-source rescans, and configuring exclusion patterns.</em>
</p>

### 2. Review People & Suggested Matches
Select any person in the left sidebar to view their **Confirmed Faces** alongside **Suggested Matches**. Use the live **Confidence Threshold** slider to adjust how strict the suggestions are, and confirm or reject matches individually or in bulk. You can also sort people by suggestions, tagged count, first name, or last name, and adjust thumbnail sizes (`72px`–`260px`).

<!-- TODO: Add screenshot of Unnamed Face Clusters view -->

### 3. Tag Faces in Full-Photo View
Double-click any face thumbnail or open any image from **All Photos** to launch the interactive **Full-Photo Tagger**:
- Click any color-coded face box (**Green** = Tagged, **Blue** = Currently Editing, **Amber** = Suggested, **Gray** = Untagged) to assign a person from the ranked candidate picker or search by name.
- Scroll to zoom (`100%`–`800%`), drag to pan, toggle **`Face Boxes: ON/OFF`**, or click **`+ Add Box`** to draw a box around an undetected face.

<p align="center">
  <img src="https://github.com/user-attachments/assets/f057148d-45e7-4ff7-ae00-e4f73138decd" alt="Interactive Photo Tagger with face boxes and ranked person picker" width="860" />
  <br />
  <em>Full-photo tagging dialog with zoomable canvas, color-coded face boxes, and ranked candidate picker.</em>
</p>

### 4. Save Tags to Your Photos
When you're ready, save your changes globally, per folder, per person, or for selected photos. Your original file modification timestamps and existing non-person keywords are preserved.

---

## All Features

<details>
<summary>Click to expand full technical feature list</summary>

- **Face Detection & Embeddings (`InsightFace buffalo_l`):**
  - Extracts 512-D face embeddings via `insightface` + `onnxruntime` / `onnxruntime-gpu`.
  - Supports **NVIDIA CUDA 13** (RTX 50-series / Blackwell), **NVIDIA CUDA 12**, **Windows DirectML**, and **CPU** execution with an isolated GPU safety probe and automatic CPU fallback.
- **Adaptive Suggestions & Clustering (Zero Retraining):**
  - Vectorized NumPy hybrid cosine similarity (`65% max + 35% top-3 average`) with per-person rejection memory and live confidence threshold slider.
  - **Unnamed Face Clusters** using `scikit-learn` sorted by **Best Guess %** or **Cluster Size**.
- **SQLite Storage Layer (`faces.db` + `thumbs.db`):**
  - Stores 512-D embeddings in `.cache/faces.db` and cropped face thumbnails in `.cache/thumbs.db` (zero loose `.jpg` clutter).
  - Learned face embeddings persist even if you remove a source folder.
- **Dual-Format, Timestamp-Preserving Metadata Export:**
  - Pure-Python XMP XML reader + ExifTool `-G1` merger supporting **Picasa / MWG (`XMP-mwg-rs:RegionInfo`)**, **Windows Live Photo Gallery / Windows People (`XMP-MP:RegionInfo`)**, and legacy `.picasa.ini` sidecar files.
  - Batch ExifTool writer writes **both** `XMP-mwg-rs:RegionInfo` and `XMP-MP:RegionInfo` plus flat keywords (`XMP-dc:Subject`, `IPTC:Keywords`) in batches of ~150 files while strictly preserving non-person keywords and original file modification timestamps.
  - Supports global, per-folder, per-person, and selected-photo saves.
- **Interactive UI (`PyQt6`):**
  - Hierarchical **All Photos** folder tree with **Include subfolders** toggle, **Missing Matches Only** checkbox, filter modes (*All Photos*, *Missing Matches*, *No Matches Yet*, *Has Any Faces*, *Fully Tagged*, *Has Unsaved Tags*), and filename search.
  - `PhotoPreviewDialog` with `100%`–`800%` cursor-anchored scroll-wheel zoom, drag-to-pan, `48px` ranked candidate picker rows, `ClearOnClickLineEdit`, and manual face box drawing (excluded from AI cosine-similarity pools).

</details>

---

## Additional Info

### Configuration / Data Files
By default, `.cache/faces.db` and `.cache/thumbs.db` are stored in the project root (or next to `AI Face Tagger.exe` when compiled). You can override the cache location with `--data-dir`:
```bash
python app/main.py --data-dir "/path/to/cache"
```

### Project Structure
<details>
<summary>Click to expand repository structure</summary>

```text
Photo - AI Face Tagger/
├── app/
│   ├── main.py                  # MainWindow, QThread workers & entry point
│   ├── database.py              # SQLite faces.db & thumbs.db storage layer
│   ├── face_engine.py           # InsightFace detection, clustering & suggestion engine
│   ├── metadata_writer.py       # Pure-Python XMP reader + ExifTool batch writer
│   ├── ui_widgets.py            # PyQt6 views, delegates, photo tagger & dialogs
│   ├── icon.ico                 # Multi-resolution Windows app icon
│   └── icon.png                 # App icon PNG
├── releases/
│   └── build_exe.bat            # PyInstaller Windows EXE builder (outputs into releases/)
├── Install (Windows).bat        # Windows installer (.venv + GPU/CPU backend + ExifTool)
├── Run (Windows).bat            # Windows launcher
├── Install (Linux & macOS).sh   # Linux & macOS installer
├── Run (Linux & macOS).sh       # Linux & macOS launcher
├── requirements.txt
├── CHANGELOG.md
└── README.md
```

</details>

See [CHANGELOG.md](CHANGELOG.md) for full release notes.
