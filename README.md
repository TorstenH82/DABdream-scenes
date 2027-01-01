# DABdream+ scenes

Visualization scenes for the Android app **DABdream+**, downloaded by the app's scene catalog.
Served with GitHub Pages: `https://torstenh82.github.io/DABdream-scenes/catalog.json`.

The scenes are encrypted with their own store key and run only in DABdream+ versions with the scene catalog. Paid scenes are bought in the app through
Google Play. All rights reserved, see [LICENSE](LICENSE).

**Write your own scene:** see the [scene guide](SCENE_GUIDE.md).

## Layout

```
catalog.json                               generated
inbox/                                     new scenes go here (see below)
scenes/<id>/<id>-v<version>.ddsx           encrypted scene
scenes/<id>/<id>-v<version>-thumb.webp     still, 480x270           (generated)
scenes/<id>/<id>-v<version>-preview.webp   animated loop, 640x360   (generated)
tools/build.py                             builds everything above from the .ddsx files
tools/translations.json                    texts in languages added after a scene was published
```

Files are never changed in place: a new version of a scene gets new file names, and
`catalog.json` points to the newest one.

## Publishing

Only the ready, encrypted `.ddsx` comes here. Name, description, version and preview settings
are inside the scene:

```
/* @product scene_<id> version=<n> minApp=<versionCode> [free] */
/* @store
{
  "name":        { "en": "…", "de": "…" },
  "description": { "en": "…", "de": "…" },
  "preview":     { "accent": [0.1, 0.45, 0.9], "start": 0.7, "seconds": 6.35, "fps": 12,
                   "slideshow": [0.55, 0.08, 0.95, 0.92] }
}
*/
```

1. Put the `.ddsx` into `inbox/` (any file name) and push, or upload it there on GitHub.
2. The GitHub Action **Build catalog** (`.github/workflows/build.yml`) decrypts it in memory
   (repository secret `STORE_KEY`), moves it to `scenes/<id>/<id>-v<n>.ddsx`, renders the
   thumbnail and the animated preview (headless Chromium, synthetic music), rewrites
   `catalog.json` and commits the result.
3. A changed scene needs a higher `version=`; the Action refuses a changed file under a
   published version. Re-render a preview: Actions → Build catalog → Run workflow, with the id.

A new language for published scenes needs no new versions: put the texts into
`tools/translations.json` (`{"<id>": {"description": {"pl": "…"}}}`) and push. Texts inside a
scene win over this file.

`preview` (all optional): `accent` = station colour for the previews, `start` = scene time of the
first frame (s), `seconds` = loop length, `fps`, `slideshow` = iSlideshow rectangle (a dark
placeholder is drawn there).

## catalog.json (format 1)

```json
{
  "format": 1,
  "updated": "2026-12-08",
  "scenes": [
    {
      "id": "aurora",
      "product": "scene_aurora",
      "free": false,
      "version": 2,
      "name": { "en": "Aurora", "de": "Polarlicht" },
      "description": { "en": "…", "de": "…" },
      "minAppVersion": 261209,
      "file": "scenes/aurora/aurora-v2.ddsx",
      "size": 123456,
      "sha256": "…",
      "thumb": "scenes/aurora/aurora-v2-thumb.webp",
      "preview": "scenes/aurora/aurora-v2-preview.webp",
      "added": "2026-12-08T15:05:51Z",   // UTC time of the first publication (newest first in the app)
      "updated": "2026-12-10"
    }
  ]
}
```

- `product`: Google Play one-time product id; the price comes from Google Play, not from here.
  `null` for a free scene.
- `free`: `true` = download and use without purchase (no Google Play product).
- `name` / `description`: by language code; the app falls back to `en`.
- `minAppVersion`: app `versionCode` needed; older apps hide the scene.
- `file`, `thumb`, `preview`: relative to `catalog.json`.
- `sha256`, `size`: of the `.ddsx` file as served; the app checks them after the download.
- Unknown fields are ignored by the app; a higher `format` means an incompatible change.

`catalog.json` and the preview images are generated; do not edit them by hand.
