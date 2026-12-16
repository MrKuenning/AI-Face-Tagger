# AI Face Tagger v1.2 (Picasa Like Face Tagging)

A PyQt6 desktop application replicating Picasa's face detection, clustering, adaptive people-suggestion. It uses universal standard face tag metadata preserves the file timestamps.

## Highlights
- **GPU & CPU Acceleration (`InsightFace buffalo_l`):** Can be GPU accelerated (**NVIDIA CUDA 13** for RTX 50-series / Blackwell, **NVIDIA CUDA 12**, and **Windows DirectML**) with an isolated GPU safety probe and automatic fallback, while still running decently on **CPU-only** systems.
- **SQLite `faces.db` + `thumbs.db`:** Stores 512-D embeddings in `.cache/faces.db` and cropped face thumbnails in `.cache/thumbs.db` (zero loose `.jpg` clutter). Learned face embeddings persist even if you remove a folder.
- **Fast Large-Library Scanning (100k+ Photos):** Streams metadata & face detection in 200-photo resumable chunks with 4-thread parallel JPEG `draft()` prefetching, batched `thumbs.db` writes, and live throughput (`photos/sec`).
- **Adaptive Suggestions & Clustering (Zero Retraining):** Vectorized NumPy hybrid cosine similarity (`65% max + 35% top-3 average`) with per-person rejection memory, configurable thresholds in **Settings...**, and **Unnamed Face Clusters** sorted by **Best Guess %** or **Cluster Size** (with direct guessing/tagging inside **Inspect All**).
- **Dual-Format, Timestamp-Preserving Metadata Export:** Reads and writes **both** Picasa/MWG Face Regions (`XMP-mwg-rs:RegionInfo`) and Windows People / WLPG Regions (`XMP-MP:RegionInfo`) plus optional flat keywords (`XMP-dc:Subject`, `IPTC:Keywords`) in batches via ExifTool while strictly preserving non-person keywords and original file modification timestamps. Supports global, per-folder, per-person, and selected-photo saves, plus a one-click **Remove Person Names from Existing Photo Keywords** cleanup tool in **Settings...**.

---

## Features & Workflow

### 1. Adaptive People Manager & Match Suggestions
Browse your library by person in the Picasa-style sidebar (sortable by suggestions, tagged count, first name, or last name). Selecting a person shows their **Confirmed Faces** alongside **Suggested Matches** scored in real time against their learned face embeddings. Tune thresholds and export formats in **Settings...**, confirm or reject suggestions individually or in bulk, and adjust thumbnail sizes (`72px`–`260px`) across all views.

<p align="center">
  <img src="https://github.com/user-attachments/assets/31c6cd27-03c6-4429-b518-0d3b28a054c4" alt="People Manager showing confirmed faces and suggested matches" width="860" />
  <br />
  <em>Person view displaying confirmed tags alongside AI-suggested photo matches with confidence scores.</em>
</p>

### 2. Interactive Full-Photo Tagger (Docked or Pop-Out)
Open any image from **All Photos** (with its hierarchical **Folder Tree** and **Missing Matches Only** filter) or double-click any face thumbnail to tag everyone in the photo at once:
- **Docked or Popped Out:** Opens seamlessly inside the main window (`← Back` / `Esc` returns to your grid; sidebar stays clickable), or click **`Pop Out ↗`** to detach into a reusable **non-modal** window that updates live whenever you click a new photo in the main window.
- **Color-coded face boxes:** **Green** = Tagged (glow = selected), **Blue** = Editing Untagged, **Amber** = Suggested, **Gray** = Untagged.
- **Fast ranked picker:** Shows the top likely contenders with match percentages and avatars, plus click-to-clear instant search across all people.
- **Zoom, pan & manual boxes:** Scroll wheel to zoom (`100%`–`800%`), drag to pan, toggle **`Face Boxes: ON/OFF`**, or draw a **`+ Add Box`** around any undetected face.

<p align="center">
  <img src="https://github.com/user-attachments/assets/f057148d-45e7-4ff7-ae00-e4f73138decd" alt="Interactive Photo Tagger with face boxes and ranked person picker" width="860" />
  <br />
  <em>Full-photo tagging dialog with zoomable canvas, color-coded face boxes, and ranked candidate picker.</em>
</p>

### 3. Photo Library Folders & Exclusions
Attach permanent photo library folders, force-rescan a single source without re-scanning your entire collection, and automatically prune deleted photos. Use wildcard **Exclude** patterns (pre-filled with common thumbnail/cache directories like `@eaDir`, `.thumbnails`, `thumbnails`, `thumbs`, `.picasaoriginals`, `.cache`) to keep unwanted folders out of your library. Drag-and-drop and one-time **Quick Scan** are also supported.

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
├── Run (Windows).bat            # Windowless Windows launcher (pass --console for debug terminal)
├── Install (Linux & macOS).sh   # Linux & macOS installer
├── Run (Linux & macOS).sh       # Linux & macOS launcher
├── requirements.txt
├── CHANGELOG.md
└── README.md
```

## Setup & Running

### Windows
**Easy Option (Pre-compiled EXE):**
- Download the compiled **`AI Face Tagger.exe`** from the [GitHub Releases](https://github.com/MrKuenning/AI-Face-Tagger/releases/) page and run it directly (no Python setup required).

**From Source:**
1. Double-click **`Install (Windows).bat`** (creates `.venv`, installs dependencies, lets you choose CUDA 13 / CUDA 12 / DirectML / CPU, and offers to install ExifTool via `winget`).
2. Double-click **`Run (Windows).bat`** to launch the app.
3. *(Optional)* Double-click **`releases\build_exe.bat`** to package a standalone Windows executable in `releases\AI Face Tagger.exe`.

### macOS & Linux
```bash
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
