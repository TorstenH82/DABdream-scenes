# DABdream-scenes – working notes

Public repo (GitHub Pages) with the paid visualization scenes of DABdream+.
- Only encrypted `.ddsx` files come in, through `inbox/`; store data is inside the scene
  (`@product scene_<id> version=<n> minApp=<code> [free]`, `@store {json}`). Never put `.dds` here.
- `tools/build.py` (Action "Build catalog", secret `STORE_KEY`) moves them to
  `scenes/<id>/<id>-v<n>.ddsx`, renders previews, writes `catalog.json`.
  Local run: `STORE_KEY=<key> python3 tools/build.py [--force <id>]`.
- Never change a published file in place; new versions get new file names.
- Commits: `-c user.name=TorstenH82 -c user.email=to.hoffmeister@gmail.com`, branch `main`.
- `SCENE_GUIDE.md`: public version of the app repo's `VisualizationScenes/SHADER_README.md` (without internal
  notes and store scenes, with import how-to and two examples). Carry interface changes over by hand.
