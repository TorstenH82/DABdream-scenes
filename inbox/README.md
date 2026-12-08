# inbox

Drop a ready, encrypted `.ddsx` scene here (any file name) and push, or upload it here on
GitHub (Add file → Upload files). The Action "Build catalog" moves it to
`scenes/<id>/<id>-v<version>.ddsx`, renders the previews and updates `catalog.json`.
The scene must contain (add the word `free` for a scene that needs no purchase)

```
/* @product scene_<id> version=<n> minApp=<versionCode> [free] */
/* @store { "name": {...}, "description": {...}, "preview": {...} } */
```
