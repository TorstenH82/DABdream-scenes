# inbox

Drop a ready, encrypted `.ddsx` scene here (any file name) and push, or upload it here on
GitHub (Add file → Upload files). The Action "Build catalog" moves it to
`scenes/<id>/<id>-v<version>.ddsx`, renders the previews and updates `catalog.json`.
The scene must contain

```
/* @product scene_<id> version=<n> minApp=<versionCode> */
/* @store { "name": {...}, "description": {...}, "preview": {...} } */
```
