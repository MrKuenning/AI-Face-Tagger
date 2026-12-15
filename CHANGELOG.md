# Changelog

All notable changes to **AI Face Tagger** are documented in this file.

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
