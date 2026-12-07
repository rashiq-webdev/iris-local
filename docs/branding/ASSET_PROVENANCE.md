# Asset provenance rules and register

Base commit `4864226`, 2026-12-07. No new assets were created in P0.

## 1. Rules

1. **Original vector assets only.** Every logo, icon, orb, illustration and banner is drawn for this project as vector
   source (SVG or Android vector). No tracing of existing marks, no stock images, no fonts or icon sets without a
   recorded licence. Whether design tools that generate artwork (the current look is credited to a Stitch redesign in
   `android/.../JarvisDesign.kt:48`) are acceptable is an **owner decision**; if allowed, the tool, version, prompt and date
   go in the register and the output is redrawn as original vector.
2. **Record for each asset:** file path, what it is, creator (person), tool and version, creation date, source file
   path, licence, and a one-line statement of originality. Generated tool output is described by tool and date, never
   copied from another brand.
3. **No third-party marks** anywhere in shipped artwork or screenshots: no other products' names, logos or distinctive
   characters. Existing in-repo uses of third-party names are for compatibility text only (for example named tools).
4. **Fonts:** only fonts with a redistributable licence and the licence file shipped; today Inter (SIL OFL,
   `desktop/src/fonts/Inter-LICENSE.txt`, `static/fonts/Inter-LICENSE.txt`).
5. **Exports are reproducible:** each PNG, ICO and BMP is produced by a script from the SVG master and committed with the
   script; hand-edited rasters are not allowed.
6. **Review before use in any public place** (store, website, README): the owner approves the final mark after the name
   gate (`docs/release/IRIS_REBRANDING_CHECKLIST.md`). A conflict search for the mark (a design search, separate from the name
   search) is a gate item.
7. **Old assets** (the Jarvis icons) stay in history; they are replaced, not edited in place, and the register keeps their
   removal date.

## 2. Register (template)

| Asset | Path | Created by | Tool and version | Date | Source file | Licence | Originality statement |
|---|---|---|---|---|---|---|---|
| (none created yet) | | | | | | | |

## 3. Existing assets found (for the replacement list)

| Path | Kind |
|---|---|
| `desktop/src-tauri/icons/*` (32x32, 64x64, 128x128, 128x128@2x, Square30 to 310, StoreLogo, `icon.ico`, `icon.icns`, `icon.png`) | Windows and bundle icons |
| `android/app/src/main/res/drawable/ic_launcher_foreground.xml`, `mipmap-anydpi-v26/ic_launcher.xml`, `mipmap-xxxhdpi/ic_launcher.png` | Android launcher |
| `android/app/src/main/res/drawable/ic_stat_jarvis.xml` | notification icon |
| `static/icons/icon-192.png`, `icon-512.png`, `badge-96.png`, `jarvis.ico` | web and call page |
| `website/app/Screenshots.tsx`, `website/data/screenshots.json` and the images they reference | website imagery, to be regenerated |
No per-file provenance register exists. `docs/product/OPEN_SOURCE_READINESS.md:89` records the question "own artwork? owner to confirm who made them" as open. P2 should close it and replace the files with registered originals.

## 3. Iris logo (2026-12-07), supersedes the earlier hand-drawn mark

| Asset | Path | Created by | Tool and version | Date | Source file | Licence | Originality statement |
|---|---|---|---|---|---|---|---|
| Iris mark, full colour | `brand/iris/iris-mark.svg` | Generated design, owner-directed | Google Stitch, project 13663376062958508468 | 2026-12-07 | the owner's reference image of a glowing eye with a camera-aperture spiral iris, used as direction only | Apache-2.0 with the project (owner-approved generated art) | Generated for this project; no third-party artwork or marks were traced or copied |
| Iris mark, single colour | `brand/iris/iris-mark-mono.svg` | same | same | 2026-12-07 | same | same | same |
| Iris mark, small sizes | `brand/iris/iris-mark-small.svg` | same | same | 2026-12-07 | same | same | same |
| Derived icons and exports | `desktop/src-tauri/icons/`, `static/icons/`, `android/app/src/main/res/` (launcher, notification, in-app vectors), `website/app/`, `website/public/`, `brand/iris/mark/` | `scripts/build_iris_logo_assets.py` | Python, Pillow, Microsoft Edge headless | 2026-12-07 | the three SVGs above (plus `brand/iris/mark/iris-mark-tiny.svg` and `iris-mark-notification.svg`, simplified derivatives written by the script) | same | Mechanical renders of the masters; nothing is hand-edited |

The owner approved using generated art for the logo (rule 1 above is thereby answered for this mark). The earlier
hand-drawn symbol under `brand/iris/symbol/`, `brand/iris/windows/` and related folders is superseded and no longer
wired into any product surface; the files stay for history.
