# AI Face Tagger v1.1 (Picasa-Style Desktop App)

A PyQt6 desktop application replicating Picasa's face detection, clustering, adaptive people-suggestion, and safe timestamp-preserving metadata-tagging workflow for large local photo libraries.

## Highlights
- **Fast Incremental Scanning & Exclusions:** Recursively scans `.jpg`, `.jpeg`, `.png`, `.webp`, `.tif`, and `.tiff` files, skipping unchanged files, pruning deleted files automatically, and excluding thumbnail/cache folders via wildcard patterns (`@eaDir, .thumbnails, thumbnails, thumbs, .picasaoriginals, .cache`). Also supports drag-and-drop and one-time **Quick Scan**.
- **GPU & CPU Acceleration (`InsightFace buffalo_l`):** Supports **NVIDIA CUDA 13** (RTX 50-series / Blackwell), **NVIDIA CUDA 12**, **Windows DirectML**, and **CPU** with an isolated GPU safety probe and automatic fallback.
- **SQLite `faces.db` + `thumbs.db`:** Stores 512-D embeddings in `.cache/faces.db` and cropped face thumbnails in `.cache/thumbs.db` (zero loose `.jpg` clutter). Learned face embeddings persist even if you remove a folder.
- **Adaptive Suggestions & Clustering (Zero Retraining):** Vectorized NumPy hybrid cosine similarity (`65% max + 35% top-3 average`) with per-person rejection memory, live confidence threshold slider, and **Unnamed Face Clusters** sorted by **Best Guess %** or **Cluster Size**.
- **Browse by Face or by Image (`All Photos`):** Includes a hierarchical **Folder Tree**, **Missing Matches Only** toggle, global **Thumb Size** slider (`72px`–`260px`), and an interactive **Full-Photo Tagger** with scroll-wheel zoom/pan, clickable face boxes, ranked likely contenders, manual **`+ Add Box`** drawing, and **`Face Boxes: ON/OFF`** toggle.
- **Dual-Format, Timestamp-Preserving Metadata Export:** Reads and writes **both** Picasa/MWG Face Regions (`XMP-mwg-rs:RegionInfo`) and Windows People / WLPG Regions (`XMP-MP:RegionInfo`) plus flat keywords (`XMP-dc:Subject`, `IPTC:Keywords`) in batches of ~150 files via ExifTool while strictly preserving non-person keywords and original file modification timestamps. Supports global, per-folder, per-person, and selected-photo saves.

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
├── requirements.txt
├── CHANGELOG.md
└── README.md
```

## Setup & Running

### Windows
1. Double-click **`install.bat`** (creates `.venv`, installs dependencies, lets you choose CUDA 13 / CUDA 12 / DirectML / CPU, and offers to install ExifTool via `winget`).
2. Double-click **`run.bat`** to launch the app.
3. *(Optional)* Double-click **`build_exe.bat`** to package a standalone Windows executable in `dist\AI Face Tagger\AI Face Tagger.exe`.

### macOS & Linux
```bash
chmod +x install.sh run.sh
./install.sh
./run.sh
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
