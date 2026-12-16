# AI Face Tagger v1.1 (Picasa-Style Desktop App)

A PyQt6 desktop application replicating Picasa's face detection, clustering, adaptive people-suggestion, and safe timestamp-preserving metadata-tagging workflow for large local photo libraries.

## Highlights
- **Fast Incremental Scanning & Exclusions:** Recursively scans `.jpg`, `.jpeg`, `.png`, `.webp`, `.tif`, and `.tiff` files, skipping unchanged files, pruning deleted files automatically, and excluding thumbnail/cache folders via wildcard patterns (`@eaDir, .thumbnails, thumbnails, thumbs, .picasaoriginals, .cache`). Also supports drag-and-drop and one-time **Quick Scan**.
- **GPU & CPU Acceleration (`InsightFace buffalo_l`):** Supports **NVIDIA CUDA 13** (RTX 50-series / Blackwell), **NVIDIA CUDA 12**, **Windows DirectML**, and **CPU** with an isolated GPU safety probe and automatic fallback.
- **SQLite `faces.db` + `thumbs.db`:** Stores 512-D embeddings in `.cache/faces.db` and cropped face thumbnails in `.cache/thumbs.db` (zero loose `.jpg` clutter). Learned face embeddings persist even if you remove a folder.
- **Adaptive Suggestions & Clustering (Zero Retraining):** Vectorized NumPy hybrid cosine similarity (`65% max + 35% top-3 average`) with per-person rejection memory, live confidence threshold slider, and **Unnamed Face Clusters** sorted by **Best Guess %** or **Cluster Size**.
- **Browse by Face or by Image (`All Photos`):** Includes a hierarchical **Folder Tree**, **Missing Matches Only** toggle, global **Thumb Size** slider (`72px`–`260px`), and an interactive **Full-Photo Tagger** with scroll-wheel zoom/pan, clickable face boxes, ranked likely contenders, manual **`+ Add Box`** drawing, and **`Face Boxes: ON/OFF`** toggle.
- **Dual-Format, Timestamp-Preserving Metadata Export:** Reads and writes **both** Picasa/MWG Face Regions (`XMP-mwg-rs:RegionInfo`) and Windows People / WLPG Regions (`XMP-MP:RegionInfo`) plus flat keywords (`XMP-dc:Subject`, `IPTC:Keywords`) in batches of ~150 files via ExifTool while strictly preserving non-person keywords and original file modification timestamps. Supports global, per-folder, per-person, and selected-photo saves.

---

## Features & Workflow

### 1. Adaptive People Manager & Match Suggestions
Browse your library by person in the Picasa-style sidebar (sortable by suggestions, tagged count, first name, or last name). Selecting a person shows their **Confirmed Faces** alongside **Suggested Matches** scored in real time against their learned face embeddings. Adjust the live **Confidence Threshold** slider, confirm or reject suggestions individually or in bulk, and adjust thumbnail sizes (`72px`–`260px`) across all views.

<p align="center">
  <img src="https://github.com/user-attachments/assets/31c6cd27-03c6-4429-b518-0d3b28a054c4" alt="People Manager showing confirmed faces and suggested matches" width="860" />
  <br />
  <em>Person view displaying confirmed tags alongside AI-suggested photo matches with confidence scores.</em>
</p>

<img width="642" height="472" alt="2026-12-15 15_18_45-Photo Library Folders   Exclusions" src="https://github.com/user-attachments/assets/963edf32-0abf-4bfc-b9fd-34eb32d70df4" />
screen shot of adding folders screen.
### 2. Interactive Full-Photo Tagger
Open any image from **All Photos** (with its hierarchical **Folder Tree** and **Missing Matches Only** filter) or double-click any face thumbnail to tag everyone in the photo at once:
- **Color-coded face boxes:** **Green** = Tagged (glow = selected), **Blue** = Editing Untagged, **Amber** = Suggested, **Gray** = Untagged.
- **Fast ranked picker:** Shows the top likely contenders with match percentages and avatars, plus click-to-clear instant search across all people.
- **Zoom, pan & manual boxes:** Scroll wheel to zoom (`100%`–`800%`), drag to pan, toggle **`Face Boxes: ON/OFF`**, or draw a **`+ Add Box`** around any undetected face.

<p align="center">
  <img src="https://github.com/user-attachments/assets/f057148d-45e7-4ff7-ae00-e4f73138decd" alt="Interactive Photo Tagger with face boxes and ranked person picker" width="860" />
  <br />
  <em>Full-photo tagging dialog with zoomable canvas, color-coded face boxes, and ranked candidate picker.</em>
</p>

<img width="1404" height="794" alt="2026-12-15 15_20_37-AI Face Tagger v1 1 — Picasa-Style People Manager" src="https://github.com/user-attachments/assets/31c6cd27-03c6-4429-b518-0d3b28a054c4" />
screen shot of a person screen suggesting new photos that may be a match.
### 3. Photo Library Folders & Exclusions
Attach permanent photo library folders, force-rescan a single source without re-scanning your entire collection, and automatically prune deleted photos. Use wildcard **Exclude** patterns (pre-filled with common thumbnail/cache directories like `@eaDir`, `.thumbnails`, `thumbnails`, `thumbs`, `.picasaoriginals`, `.cache`) to keep unwanted folders out of your library. Drag-and-drop and one-time **Quick Scan** are also supported.

<img width="1518" height="936" alt="2026-12-15 15_21_26-Photo Tagger (2_6) — 5 jpg" src="https://github.com/user-attachments/assets/f057148d-45e7-4ff7-ae00-e4f73138decd" />
screenshot of opening a photo and tagging faces in the screen.
<p align="center">
  <img src="https://github.com/user-attachments/assets/963edf32-0abf-4bfc-b9fd-34eb32d70df4" alt="Photo Library Folders and Exclusions dialog" width="560" />
  <br />
  <em>Folder manager for adding photo sources, forcing single-source rescans, and configuring exclusion patterns.</em>
</p>

---

## Project Layout
```text
Photo - AI Face Tager/
├── app/
│   ├── main.py             # MainWindow, QThread workers & entry point
│   ├── database.py         # SQLite faces.db & thumbs.db storage layer
│   ├── face_engine.py      # InsightFace detection, clustering & suggestion engine
│   ├── metadata_writer.py  # Pure-Python XMP reader + ExifTool batch writer
│   ├── ui_widgets.py       # PyQt6 views, delegates, photo tagger & dialogs
│   ├── icon.ico            # Multi-resolution Windows app icon
│   └── icon.png            # App icon PNG
├── install.bat / install.sh
├── run.bat     / run.sh
├── build_exe.bat           # PyInstaller Windows EXE builder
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

## Setup & Running

### Windows
1. Double-click **`install.bat`** (creates `.venv`, installs dependencies, lets you choose CUDA 13 / CUDA 12 / DirectML / CPU, and offers to install ExifTool via `winget`).
2. Double-click **`run.bat`** to launch the app.
3. *(Optional)* Double-click **`build_exe.bat`** to package a standalone Windows executable in `dist\AI Face Tagger\AI Face Tagger.exe`.
1. Double-click **`Install (Windows).bat`** (creates `.venv`, installs dependencies, lets you choose CUDA 13 / CUDA 12 / DirectML / CPU, and offers to install ExifTool via `winget`).
2. Double-click **`Run (Windows).bat`** to launch the app.
3. *(Optional)* Double-click **`releases\build_exe.bat`** to package a standalone Windows executable in `releases\AI Face Tagger.exe`.

### macOS & Linux
```bash
chmod +x install.sh run.sh
./install.sh
./run.sh
chmod +x "Install (Linux & macOS).sh" "Run (Linux & macOS).sh"
./"Install (Linux & macOS).sh"
./"Run (Linux & macOS).sh"
```

### ExifTool Installation
ExifTool is required to write face tags back to photo files (reading existing XMP tags works even without ExifTool):
- **Windows:** `winget install --id OliverBetz.ExifTool -e` *(or accept the automatic in-app prompt)*
- **macOS:** `brew install exiftool`
- **Linux (Debian/Ubuntu):** `sudo apt install libimage-exiftool-perl`

### Custom Data Directory
By default, `.cache/faces.db` and `.cache/thumbs.db` are stored in the project root (or next to the `.exe` when compiled). Override with `--data-dir`:
```bash
python app/main.py --data-dir "/path/to/cache"
```

See [CHANGELOG.md](CHANGELOG.md) for full release notes.
