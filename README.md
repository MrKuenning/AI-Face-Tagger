<p align="center">
  🚀 <strong><a href="https://mrkuenning.github.io">Explore more apps &amp; tools in the MrKuenning App Portfolio →</a></strong>
</p>

# AI Face Tagger

<p align="center">
  <img src="app/icon.png" alt="AI Face Tagger Logo" width="128" />
</p>

<<<<<<< HEAD
A desktop photo-organizing app that automatically detects faces, groups similar people together, and saves face tags directly into your photos for anyone managing a large personal photo library.

<p align="center">
  <img src="https://img.shields.io/badge/Version-v1.1-blue?style=flat" alt="Version v1.1" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/UI-PyQt6-41CD52?style=flat&logo=qt&logoColor=white" alt="PyQt6" />
  <img src="https://img.shields.io/badge/Engine-InsightFace-orange?style=flat" alt="InsightFace" />
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey?style=flat" alt="Windows | macOS | Linux" />
=======
<p align="center">
  A fast, offline Picasa-style desktop app for families and photo enthusiasts to automatically find, group, and tag people across large local photo libraries without changing original photo dates.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Version-1.2-blue?style=flat" alt="Version 1.2" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/UI-PyQt6-41CD52?style=flat&logo=qt&logoColor=white" alt="PyQt6" />
  <img src="https://img.shields.io/badge/Engine-InsightFace%20%2B%20ONNX%20Runtime-FF6F00?style=flat" alt="InsightFace + ONNX Runtime" />
  <img src="https://img.shields.io/badge/Platforms-Windows%20%7C%20Linux%20%7C%20macOS-555555?style=flat" alt="Windows | Linux | macOS" />
>>>>>>> 978a713289969fd59c8a30963be8cf9cc7f7a393
</p>

---

<<<<<<< HEAD
<!-- TODO: Add screenshot of the main app UI -->

---

## Key Features

- **Automatic Face Detection & Grouping:** Scans your photo folders, finds faces, and groups unnamed faces of the same person together so you can tag dozens of photos at once.
- **Smart People Suggestions:** Learns what each person looks like as you tag them and suggests matching faces across your library with a live confidence slider.
- **Interactive Full-Photo Tagger:** Open any photo to see color-coded boxes around every face, zoom and pan around group shots, or draw a box manually if a face was missed.
- **Browse by Person or by Folder:** Switch between a Picasa-style People sidebar and a full folder tree with filters to quickly find untagged or partially tagged photos.
- **Safe, Standard Photo Tagging:** Saves people's names directly into your photo files so other photo apps can read them, while keeping your original photo dates and other tags intact.
- **Fast on GPU, Smooth on CPU:** Supports graphics-card acceleration for large libraries, while still running decently on CPU-only computers.

=======
>>>>>>> 978a713289969fd59c8a30963be8cf9cc7f7a393
<p align="center">
  <img src="https://github.com/user-attachments/assets/31c6cd27-03c6-4429-b518-0d3b28a054c4" alt="AI Face Tagger Main Window" width="880" />
  <br />
<<<<<<< HEAD
  <em>Person view displaying confirmed tags alongside suggested photo matches.</em>
</p>

---

## Quick Start

### Prebuilt Release (Windows)
1. Download **`AI Face Tagger.exe`** from the [GitHub Releases](https://github.com/MrKuenning/AI-Face-Tagger/releases/) page.
2. Double-click **`AI Face Tagger.exe`** to launch the app (no Python installation required).
3. *(Optional)* To save tags back into your photo files, install **ExifTool** when prompted inside the app (or via `winget install --id OliverBetz.ExifTool -e`).
=======
  <em>Main People Manager showing confirmed face tags alongside automatic photo match suggestions.</em>
</p>

---

## Key Features

- **Automatic Face Grouping:** Scans your photo folders offline and groups similar-looking unnamed faces together so you can name dozens or hundreds of photos in a single click.
- **Learns as You Tag:** Every time you confirm, correct, or reject a match, suggestions immediately get smarter — while automatically ignoring blurry or back-of-head photos so they don't cause bad suggestions.
- **Full-Photo Tagging (Docked or Pop-Out):** Open any photo right inside the app (or pop it out into a second window), zoom in on small faces, pick from the top likely people, or draw a box around any face that was missed.
- **Built for Huge Photo Libraries:** Smoothly handles libraries with 100,000+ photos, lets you filter clusters and photos by folder, skip thumbnail/cache folders, and pause and resume scans anytime.
- **Safe, Universal Photo Tags:** Reads your existing people tags and writes updated tags back into your photos in a standard way that other photo apps understand — while strictly preserving your original photo dates and other keywords.
- **100% Local & Private:** Runs completely on your own computer with optional graphics-card acceleration and automatic fallback if you don't have a dedicated graphics card.

<p align="center">
  <img src="https://github.com/user-attachments/assets/f057148d-45e7-4ff7-ae00-e4f73138decd" alt="Interactive Full-Photo Tagger" width="840" />
  <br />
  <em>Full-photo tagger with zoom, color-coded face boxes, and one-click ranked person picker.</em>
</p>

<!-- TODO: Add screenshot of Unnamed Face Clusters view (showing folder filter + one-click "Tag as <Name>" buttons) -->

---

## Quick Start

### Prebuilt Release (Windows — Recommended)
1. Download the latest Windows release from the [GitHub Releases](https://github.com/MrKuenning/AI-Face-Tagger/releases/) page and unzip it to a folder of your choice (keep `AI Face Tagger.exe` and the `_internal` folder together).
2. Double-click **`AI Face Tagger.exe`** to launch.
3. The first time you save tags back to your photo files, if ExifTool is not yet installed, the app will offer to install it for you automatically.

### Run from Source
>>>>>>> 978a713289969fd59c8a30963be8cf9cc7f7a393

<details>
<summary>Install and Run from Source</summary>

<<<<<<< HEAD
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
=======
**Requirements:** Python **3.10+** (64-bit) and [ExifTool](https://exiftool.org/) (needed to write tags back to photo files; reading existing tags works even without it). A dedicated GPU (NVIDIA, AMD, or Intel on Windows; NVIDIA CUDA on Linux) speeds up scanning, with automatic fallback to CPU.

#### Windows
1. Clone or download this repository.
2. Double-click **`Install (Windows).bat`** — creates `.venv`, installs dependencies, lets you choose **DirectML** (universal Windows GPU), **CUDA 13 / CUDA 12** (NVIDIA), or **CPU**, and offers to install ExifTool via `winget`.
3. Double-click **`Run (Windows).bat`** to launch the app windowlessly *(pass `--console` if you want a debug terminal)*.
4. *(Optional)* Double-click **`releases\build_exe.bat`** to compile a standalone executable directly into `releases\AI Face Tagger.exe`.

#### macOS & Linux
```bash
git clone https://github.com/MrKuenning/AI-Face-Tagger.git
cd AI-Face-Tagger
>>>>>>> 978a713289969fd59c8a30963be8cf9cc7f7a393
chmod +x "Install (Linux & macOS).sh" "Run (Linux & macOS).sh"
./"Install (Linux & macOS).sh"
./"Run (Linux & macOS).sh"
```

<<<<<<< HEAD
=======
**Installing ExifTool manually (if needed):**
- **Windows:** `winget install --id OliverBetz.ExifTool -e`
- **macOS:** `brew install exiftool`
- **Linux (Debian/Ubuntu):** `sudo apt install libimage-exiftool-perl`

>>>>>>> 978a713289969fd59c8a30963be8cf9cc7f7a393
</details>

---

## Usage Guide

<<<<<<< HEAD
### 1. Add Your Photo Folders
Open the **Photo Library Folders** dialog to attach permanent photo folders or run a one-time **Quick Scan** (drag-and-drop is also supported). You can add wildcard **Exclude** patterns (pre-filled with common cache/thumbnail folders like `@eaDir`, `.thumbnails`, and `.cache`) and force-rescan a single folder without re-scanning your entire library.
=======
### 1. Adding Folders & Scanning Your Library
1. Click **`Folders...`** in the top toolbar to add one or more permanent photo folders.
2. *(Optional)* Customize the **Exclude** patterns to skip thumbnail or cache directories (pre-filled with common ones like `@eaDir`, `.thumbnails`, `thumbnails`, `thumbs`, `.picasaoriginals`, `.cache`).
3. Click **`Scan Library`** (incremental — skips unchanged photos and prunes deleted files). You can also drag & drop photos/folders onto the window or use **`Quick Scan ▾`** for a one-time folder or file scan.
>>>>>>> 978a713289969fd59c8a30963be8cf9cc7f7a393

<p align="center">
  <img src="https://github.com/user-attachments/assets/963edf32-0abf-4bfc-b9fd-34eb32d70df4" alt="Photo Library Folders and Exclusions dialog" width="560" />
  <br />
  <em>Folder manager for adding photo sources, running single-source force rescans, and configuring folder exclusions.</em>
</p>

<<<<<<< HEAD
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
=======
### 2. Tagging Unnamed Face Clusters
1. Click **`Unnamed Clusters`** in the left sidebar to see groups of similar unassigned faces.
2. Use the **`Filter by Folder`** tree on the left if you want to focus on a single folder or event at a time.
3. Click the one-click **`✓ Tag as <Name> (XX%)`** button to confirm the recommended person immediately, or type any name and click **`Tag Cluster`**.
4. For large groups, click **`Inspect All`** to view every face in the cluster, confirm/tag the whole group right there, or double-click a face to step through the cluster's photos with **`◀ Prev`** / **`Next Photo ▶`**.
5. Adjust the **`Clustering: Stricter ←→ Looser`** slider and click **`Re-cluster Faces`** if you want tighter or broader groups.

<!-- TODO: Add screenshot of Unnamed Face Clusters view with folder filter sidebar and "✓ Tag as <Name>" pills -->

### 3. Confirming Suggestions & Managing People
1. Select any person in the left **`People`** list (searchable and sortable by *Pending Suggestions*, *# Tagged*, *First Name*, or *Last Name*).
2. Review their **Confirmed** faces and **Suggested Matches** side by side.
3. Click **✓** to confirm, **✕** to reject (so the app learns not to suggest that face again), or click **`Confirm All Above Threshold`** for fast bulk tagging.
4. Right-click any person to **Rename**, **Merge** duplicates, or **Delete**; right-click any confirmed face to **Set as Person Avatar**, **Reclassify**, or **Exclude from AI Training** (great for blurry, costumed, or back-of-head shots).

### 4. Tagging Full Photos (Docked or Pop-Out)
1. Double-click any photo or face thumbnail to open the **Photo Tagger** inside the main window (click **`← Back`** or press **`Esc`** to return; the left sidebar stays clickable at all times).
2. Prefer a two-window layout? Click **`Pop Out ↗`** to detach the tagger into a non-modal floating window — clicking any new photo in the main window replaces the photo live. Click **`↙ Dock`** to snap it back in.
3. Use the color-coded face boxes (**Green** = Tagged, glow = Selected; **Blue** = Editing Untagged; **Amber** = Suggested; **Gray** = Untagged), scroll wheel to zoom (`100%`–`800%`), drag to pan, **`Face Boxes: ON/OFF`** to inspect faces clearly, **`+ Add Box`** to draw a manual face box, and **`Save Tags to File`** to write tags to just that single photo.

### 5. Browsing All Photos & Filtering
1. Click **`All Photos`** in the left sidebar to browse by image with a full hierarchical **Folder Tree**.
2. Check **`Missing Matches Only`** (or choose a filter like *Has Unsaved Tags* or *Fully Tagged*) to focus on photos that still need attention.
3. Select specific photos and click **`Save Selected`**, or select a folder and click **`Save Folder Tags`** to save metadata for just that scope.

<!-- TODO: Add screenshot of All Photos view showing the Folder Tree, Missing Matches Only filter, and photo status breakdown -->

### 6. Saving Tags & Configuring Settings
1. Click **`Save Pending Tags to Photos`** in the top toolbar to write all pending changes in batches while keeping original file timestamps intact.
2. Click **`Settings...`** to configure:
   - Whether to also save person names as flat keyword tags (plus a one-click **`Remove Person Names from Existing Photo Keywords...`** cleanup tool).
   - Which face-region formats to write, ExifTool batch size, and optional custom ExifTool path.
   - Suggestion threshold, cluster distance, minimum face detection score, default thumbnail size, and Photo Tagger workflow preferences.

<!-- TODO: Add screenshot of the Settings dialog -->

---

## All Features (Technical)
>>>>>>> 978a713289969fd59c8a30963be8cf9cc7f7a393

<details>
<summary>Click to expand full technical feature list</summary>

<<<<<<< HEAD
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
=======
### Face Detection, Recognition & Clustering
- **Model:** InsightFace `buffalo_l` loaded with `allowed_modules=["detection", "recognition"]` (skips unused `2d106det`, `1k3d68`, and `genderage` models for 2–3× faster inference and lower VRAM usage).
- **Embeddings:** 512-D L2-normalized `float32` ArcFace embeddings stored as binary blobs in SQLite.
- **Execution Providers & GPU Safety Probe:** Supports `CUDAExecutionProvider` (CUDA 13 for RTX 50-series / Blackwell & CUDA 12), `DmlExecutionProvider` (Windows DirectML with `enable_mem_pattern=False` and `ORT_SEQUENTIAL`), and `CPUExecutionProvider`. Initializes GPU providers inside an isolated child process (`--probe-gpu` when frozen) before loading in the main GUI so driver crashes safely fall back instead of closing the app.
- **Adaptive Suggestion Engine (`SuggestionEngine`):**
  - Vectorized NumPy cosine similarity processed in 2,048-row batches to keep memory bounded on 100k+ face libraries.
  - **Automatic Reference Quality Gate:** Uses only clear confirmed faces (`det_score >= 0.72` and bounding box ≥ `40px`) once a person has ≥ 3 clear faces, plus per-face `exclude_from_training` override and automatic exclusion of manual boxes (`det_score = 0.0`).
  - **Outlier-Resistant Scoring:** Uses `30% max + 70% top-5 average` for people with ≥ 5 reference faces (`65% max + 35% top-3 average` below 5) with per-person rejection memory (`face_rejections`).
- **Unnamed Face Clustering (`ClusteringEngine`):** `AgglomerativeClustering` (cosine distance, average linkage) for ≤ 8,000 faces and `DBSCAN` (cosine metric) for larger libraries, with configurable distance threshold (`0.30`–`0.65`).

### Performance & Scalability (100k–170k+ Photos)
- **Streaming Resumable Scans:** Processes photos in 200-photo chunks (metadata read → detection → DB upsert) with live `photos/sec` throughput, low memory footprint, immediate Cancel support, and incremental `file_size`/`mtime` skipping.
- **Parallel Image Prefetching:** 4-thread bounded `ThreadPoolExecutor` (8-image lookahead) using EXIF-aware Pillow `img.draft("RGB", (1600, 1600))` decoding with exact full-resolution bounding-box rescaling.
- **SQLite Storage & Chunked Queries:** Thread-safe SQLite (`WAL` mode) split into `.cache/faces.db` and `.cache/thumbs.db` (180px JPEG crops stored as blobs, batched commits). All `IN (...)` queries are chunked (`size=900`) to avoid `SQLITE_MAX_VARIABLE_NUMBER` limits on large libraries.
- **Persistent Learned People:** Archives confirmed embeddings into `person_embeddings` and avatars into `thumbs.db` (`db:avatar_<id>`) when folders are removed or pruned.

### Metadata Reading & Writing
- **Supported Image Formats:** `.jpg`, `.jpeg`, `.png`, `.webp`, `.tif`, `.tiff`.
- **Metadata Readers:** Fast pure-Python XMP XML parser (128 KB header scan), legacy `.picasa.ini` / `Picasa.ini` sidecar parser, and ExifTool `-fast2 -G1 -struct` JSON batch reader.
- **Dual-Format Batch Writer:** Writes **both** `XMP-mwg-rs:RegionInfo` (Picasa / Lightroom / MWG) and `XMP-MP:RegionInfoMP` (Windows People / WLPG), plus optional flat keywords (`XMP-dc:Subject` & `IPTC:Keywords`) via persistent ExifTool (`-stay_open True -@ argfile`, `-m` minor-error tolerance, automatic stale `*_exiftool_tmp` cleanup).
- **Strict Timestamp & Keyword Preservation:** Snapshots `st_atime_ns`/`st_mtime_ns` before writing, passes `-overwrite_original` + `-FileModifyDate<FileModifyDate>`, and verifies/restores timestamps via `os.utime()`. Preserves all non-person keywords and includes a dedicated per-photo keyword cleanup batch tool.
- **Diagnostics & Packaging:** Rotating `.cache/app.log`, preserved `.cache/crash.log` / `.cache/crash.prev.log`, `faulthandler`, `sys.excepthook`, `threading.excepthook`, Qt `qInstallMessageHandler`, scrollable `SaveErrorReportDialog`, and PyInstaller `--onedir --windowed` build script.
>>>>>>> 978a713289969fd59c8a30963be8cf9cc7f7a393

</details>

---

## Additional Info

<<<<<<< HEAD
### Configuration / Data Files
By default, `.cache/faces.db` and `.cache/thumbs.db` are stored in the project root (or next to `AI Face Tagger.exe` when compiled). You can override the cache location with `--data-dir`:
=======
### Configuration & Data Files
All local app data is stored in `.cache/` inside the project root (or next to `AI Face Tagger.exe` when running the compiled build):
- **`.cache/faces.db`** — SQLite database storing folders, photo index, face bounding boxes, 512-D embeddings, people, rejections, and all saved **Settings**.
- **`.cache/thumbs.db`** — SQLite blob store for cropped face thumbnails and persistent person avatars.
- **`.cache/app.log`** — Rotating application log (2 MB × 3 backups).
- **`.cache/crash.log` & `.cache/crash.prev.log`** — Native and Python crash traces (previous crash log is preserved across restarts).

Override the cache location with `--data-dir`:
>>>>>>> 978a713289969fd59c8a30963be8cf9cc7f7a393
```bash
python app/main.py --data-dir "/path/to/cache"
```

### Project Structure
<<<<<<< HEAD
<details>
<summary>Click to expand repository structure</summary>
=======

<details>
<summary>Click to view repository layout</summary>
>>>>>>> 978a713289969fd59c8a30963be8cf9cc7f7a393

```text
Photo - AI Face Tagger/
├── app/
│   ├── main.py                  # MainWindow, QThread workers, diagnostics & entry point
│   ├── database.py              # SQLite faces.db & thumbs.db storage layer
│   ├── face_engine.py           # InsightFace detection, clustering & suggestion engine
│   ├── metadata_writer.py       # Pure-Python XMP/.picasa.ini reader + ExifTool batch writer
│   ├── ui_widgets.py            # PyQt6 views, delegates, PhotoTaggerWidget & dialogs
│   ├── icon.ico                 # Multi-resolution Windows app icon
│   ├── icon.png                 # App icon PNG
│   └── chevron_down.png         # Dropdown chevron icon
├── releases/
│   └── build_exe.bat            # PyInstaller Windows EXE builder (outputs into releases/)
├── Install (Windows).bat        # Windows installer (.venv + GPU/CPU backend + ExifTool)
├── Run (Windows).bat            # Windowless Windows launcher (pass --console for terminal)
├── Install (Linux & macOS).sh   # Linux & macOS installer
├── Run (Linux & macOS).sh       # Linux & macOS launcher
├── requirements.txt
├── CHANGELOG.md
└── README.md
```

</details>

<<<<<<< HEAD
See [CHANGELOG.md](CHANGELOG.md) for full release notes.
=======
See [CHANGELOG.md](CHANGELOG.md) for full release history.
>>>>>>> 978a713289969fd59c8a30963be8cf9cc7f7a393
