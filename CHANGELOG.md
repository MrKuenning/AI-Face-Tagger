# Changelog

All notable changes to **AI Face Tagger** are documented in this file.

## [1.2] - 2026-12-15

### Added
- **Docked Photo Tagger + Pop-Out Non-Modal Window:**
  - Opening any photo or face now displays the Photo Tagger directly inside the main window's right workspace (`← Back` / `Esc` returns to your grid, and the left sidebar stays 100% clickable with no modal blocking).
  - Click **`Pop Out ↗`** to detach the tagger into a reusable **non-modal** floating window (clicking any new photo or face in the main window updates the open floating window live); click **`↙ Dock`** to snap it back in. Your docked/popped-out preference is saved automatically.
- **Settings Dialog (`Settings...`):**
  - Persists **Metadata Export** options (*Also save person names as keyword tags*, *Write Picasa/MWG face regions*, *Write Windows People/WLPG face regions*, *ExifTool batch size*, *Custom ExifTool path*), **AI Recognition & Clustering** thresholds (*Suggestion threshold*, *Unnamed cluster distance*, *Min face detection score*), and **Display & Photo Tagger** workflow toggles (*Default thumbnail size*, *Auto-jump to next untagged face*, *Show face boxes by default*), plus **Reset to Defaults**.
  - Moved the **Suggestion Threshold** slider out of the main toolbar into **Settings...** for a cleaner top bar.
- **One-Click Keyword Cleanup Tool:**
  - Added **"Remove Person Names from Existing Photo Keywords..."** inside **Settings...** to strip person names from `XMP-dc:Subject` & `IPTC:Keywords` across existing library photos while preserving all face regions, non-person keywords, and original file timestamps.
- **Improved Unnamed Cluster Workflow:**
  - Added the **Name box**, clickable **`Guess: Name (XX%)`** badge, **`✓ Tag Entire Cluster`**, and **`Ignore Entire Cluster`** buttons directly inside the **`Inspect All`** view.
  - Clicking any face in a cluster (inline or inside `Inspect All`) now lets you step through every photo in that cluster using **`◀ Prev`** / **`Next Photo ▶`**.
- **Persistent Crash & Diagnostic Logging:**
  - Automatically rotates previous `.cache/crash.log` → `.cache/crash.prev.log`, writes rotating `.cache/app.log`, and installs `sys.excepthook`, `threading.excepthook`, and Qt's `qInstallMessageHandler` so unexpected errors are logged and surfaced instead of closing silently.

### Improved & Fixed
- **Major Scan Performance Optimizations (100k–170k+ Libraries):**
  - Streams metadata reading & face detection in **200-photo chunks** (progress starts moving within seconds, low RAM usage, instant Cancel, and full resumability).
  - Added a **4-thread bounded image prefetch pool** + fast libjpeg `draft()` decoding (`max_dim=1600`) with exact full-resolution bounding-box rescaling so GPUs (e.g. RTX 5090) are no longer starved by single-threaded JPEG decoding.
  - Reduced pure-Python XMP header reads from `2 MB` → `128 KB`, added ExifTool `-fast2`, batched `thumbs.db` commits, and added live discovery counts + scan throughput (`photos/sec`).
- **Clearer Selected-Face Distinction:** Assigned faces always stay **green** (with a green selection glow and white-bordered `✓ Name (Selected)` badge when selected), while unassigned faces being edited stand out in **blue** (`▶ EDITING: ...`) — giving instant green feedback the moment you assign a face.
- **Sidebar Layout & Accurate Cluster Counts:** Reorganized the left sidebar into **Library** (top) and **People** (with search & sort directly above the people list), and fixed `Unnamed Clusters` to display the actual cluster count instead of the unassigned face count.
- **Windowless Windows Launcher & In-Place Release Builder:** Updated `Run (Windows).bat` to launch via `pythonw.exe` (no lingering console window; `--console` available for debugging) and updated `releases/build_exe.bat` to run directly from and output cleanly into `releases/`.

## [1.1] - 2026-12-15

### Added
- **Browse by Image (`All Photos`) with Folder Tree:**
  - Hierarchical folder tree showing attached source folders, nested subfolders, photo counts, and unsaved-tag counts, with an **Include subfolders** toggle.
  - One-click **Missing Matches Only** checkbox and filter modes (*All Photos*, *Missing Matches*, *No Matches Yet*, *Has Any Faces*, *Fully Tagged*, *Has Unsaved Tags*) plus filename search.
- **Interactive Full-Photo Tagger (`PhotoPreviewDialog`):**
  - Click directly on any face bounding box on a photo to edit it (highlighted with a glowing cyan **`▶ EDITING`** frame).
  - Color legend above the photo (**Blue** = Currently Editing, **Green** = Tagged, **Amber** = Suggested above threshold, **Gray** = Untagged below threshold).
  - Large right-side **Ranked Person Picker** with `48px` clickable rows, circular avatars, **Most Likely Matches** ranked by cosine similarity (even below threshold, e.g., `Sally 35%`, `Sarah 27%`), followed by **All People (A–Z)**.
  - Click-to-clear name input (`ClearOnClickLineEdit`), high-contrast green **`✓ Assign`** button, live photo progress banner, and large **`◀ Prev`** / **`Next Photo ▶`** buttons right inside the tagging column.
  - **Scroll-wheel zoom (100%–800%) & drag-to-pan** anchored under the cursor, plus **`−` / `100%` / `+`** zoom controls and window **Maximize / Restore**.
  - **Manual Face Box Drawing:** **`+ Add Box`** (click & drag over any undetected face), **`Delete Box`**, and **`Face Boxes: ON/OFF`** grouped together in the top bar. Manual boxes export to metadata while staying excluded from AI cosine-similarity pools.
- **Dual-Format Face Tag Reading & Writing:**
  - Pure-Python XMP XML reader + ExifTool `-G1` merger supporting **Picasa / MWG (`XMP-mwg-rs:RegionInfo`)**, **Windows Live Photo Gallery / Windows People (`XMP-MP:RegionInfo`)**, and **legacy `.picasa.ini`** sidecar files.
  - Batch ExifTool writer now writes **both** `XMP-mwg-rs:RegionInfo` and `XMP-MP:RegionInfo` plus flat keywords (`XMP-dc:Subject`, `IPTC:Keywords`) while strictly preserving non-person keywords and original file modification timestamps.
- **Scoped Metadata Saving:**
  - Save only unsaved photos in a selected folder (**`Save Folder Tags`**), specific selected photos (**`Save Selected`**), or a single person (**`Save Pending (N)`**), in addition to the global **`Save Pending Tags to Photos`** button.
- **Persistent Learned People & Reclassification:**
  - Archived `person_embeddings` table and persistent `db:avatar_<id>` thumbnails so people remain remembered (shown greyed-out when `0` loaded photos match them) even after removing a source folder.
  - Reclassifying or removing a face immediately updates embeddings, records a per-person rejection, and marks the photo dirty.
- **Quick Detect, Exclusions, Sorting & Global Thumbnail Sizing:**
  - Drag-and-drop photos/folders onto the window or use **`Quick Scan ▾`** for one-time scans.
  - Folder & filename **Exclusion Patterns** (with wildcards like `@eaDir, .thumbnails, thumbnails, thumbs, *thumb*`) in **Folders...** and right-click **`Exclude & Remove Folder from Future Scans`** in the folder tree.
  - Automatic pruning of deleted files on **Scan Library** and 1-click cleanup prompt during **Save Pending Tags**.
  - Sort **People** by *Pending Suggestions*, *# Tagged*, *First Name (A–Z)*, or *Last Name (A–Z)*; sort **Unnamed Clusters** by *Best Guess %* or *Cluster Size*; alphabetical & filterable **Merge People** dialog.
  - Unified **`Thumb Size` (`72px`–`260px`)** toolbar slider controlling all views, plus full-width scrollable cluster strips for ultrawide monitors.
  - Dedicated SQLite **`thumbs.db`** thumbnail store replacing thousands of loose `.jpg` files.
- **Packaging & Cross-Platform Scripts:**
  - Reorganized Python modules into `app/`, generated multi-resolution `app/icon.ico` & `app/icon.png`, added **`build_exe.bat`** (PyInstaller `--onedir`), **`install.sh`**, and **`run.sh`**.
  - Added CUDA 13 (RTX 50-series / Blackwell), CUDA 12, DirectML, and CPU backend support with an isolated GPU probe (`--probe-gpu`) and automatic `winget` prompt for missing ExifTool on Windows.

## [1.0] - 2026-12-14

### Added
- Initial Picasa-style PyQt6 desktop application (`main.py`, `database.py`, `face_engine.py`, `metadata_writer.py`, `ui_widgets.py`, `requirements.txt`, `install.bat`, `run.bat`).
- Incremental folder scanning with InsightFace (`buffalo_l`), SQLite storage with 512-D embeddings, NumPy hybrid cosine-similarity suggestions, AgglomerativeClustering/DBSCAN unnamed face clustering, and timestamp-preserving ExifTool batch export.
