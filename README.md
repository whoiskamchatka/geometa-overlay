# GeoMeta Overlay

A Street View trainer and analyzer for Windows. Press **F8** on a Street View screen and an
overlay shows the country, its map with a dot on the spot, the place name and the
**metas** (visual clues) that gave it away.

It runs on your Claude subscription through Claude Code (Claude Agent SDK) — no API key.

> **Fair play.** This is a study and training tool. Using it during ranked or competitive
> GeoGuessr games is cheating and against GeoGuessr's rules. Use it on Google Maps, in
> practice, or to review rounds after you have guessed.

## How it works

1. **Eyes (fast model, checklist).** The model reports which catalog features it sees
   (`data/features.json`, built from community metas), plus driving side and scripts.
2. **Brain (Python, `scoring.py`).** Hard filters (driving side, script) + weighted features
   → country probabilities. Deterministic and explainable.
3. **Locate (second model call).** The model puts the photo on the map: up to 3 points
   (lat/lon) + place names, using the meta-scan countries as a hint.
4. **Final answer (`analyzer.finalize`).** The map spot has priority: the country shown is
   the country the main dot actually lies in (point-in-polygon check), so the country and
   the dot never disagree. If it differs from the meta scan, the overlay says so.
5. **Overlay.** Shown once, when everything is ready: country, its map (drawn locally from
   Natural Earth outlines — no tokens), places, clues, metas.

Before the screenshot goes to the model, the browser address bar (the URL contains
coordinates) and the Google Maps UI (address card, minimap) are blacked out.
`data/last_shot.jpg` is exactly what the model sees.

Typical speed: ~3.8 s median per analysis (Sonnet, low effort), 75–80% top-1 country
accuracy on the meta-image eval.

## Requirements

- Windows 10/11 (hotkeys, screen capture and the overlay use the Win32 API)
- Python 3.10+
- A Claude subscription and [Claude Code](https://docs.claude.com/en/docs/claude-code)
  installed and signed in

## Setup

```powershell
git clone <this repo>
cd geometa-overlay
pip install -r requirements.txt
```

### Getting the data

The repository contains **no scraped data**. Each user downloads the metas for personal,
non-commercial use with the included scripts:

```powershell
python scraper.py          # metas -> data/metas.json, images -> data/img/
python build_features.py   # metas -> feature catalog data/features.json (uses Claude, Opus)
```

`build_features.py` runs one Claude request per meta category and uses your subscription
limits. Country outlines (`data/country_shapes.json`, Natural Earth, public domain) are
included; rebuild them with `python build_maps.py` if needed.

## Usage

```powershell
python main.py
```

| Key | Action |
|---|---|
| F8 | Analyze the screen (nothing is shown if there is no Street View) |
| F9 | Hide the overlay |
| Ctrl+Shift+F8 | Quit |

Settings (models, effort, hotkeys, masks, capture mode) live in `config.py`.

Debug a single image from the console:

```powershell
python analyzer.py shot.png
```

### Accuracy check

```powershell
python eval.py --metas 30            # 30 random meta images (optimistic)
python eval.py                       # your own screenshots in eval/<Country>/*.png
python eval.py --model opus --effort low --label opus_low
```

## Files

| File | Purpose |
|---|---|
| `scraper.py` | geometas.com → `data/metas.json` + `data/img/` |
| `build_features.py` | metas → feature catalog `data/features.json` (Claude) |
| `build_maps.py` | Natural Earth → `data/country_shapes.json` |
| `countries.py` | country list, left-hand traffic, scripts |
| `analyzer.py` | both model stages + final merge |
| `scoring.py` | country scoring from detected features |
| `country_map.py` | country outline with dots, point-in-country lookup |
| `capture.py` | screenshot + blacking out the Google Maps UI |
| `overlay.py` | click-through topmost panel |
| `main.py` | hotkeys + threads |
| `eval.py` | accuracy / speed check |

## Roadmap

See [ROADMAP.md](ROADMAP.md) (in Russian for now): support for any AI (Claude API,
OpenAI-compatible, local models), accuracy presets with a tokens ↔ speed slider, region and
city level, an interactive map, a training mode, and an open meta database.

## Data sources and licenses

- Metas: [geometas.com](https://geometas.com/), which imports its content from
  [Plonk It](https://www.plonkit.net/) (licensed CC BY-NC-SA 4.0) and
  [The Digital Labyrinth](https://somerandomstuff1.wordpress.com/2019/02/08/geoguessr-the-top-tips-tricks-and-techniques/).
  Scraped data is for personal, non-commercial use and is not redistributed by this
  project.
- Country outlines: [Natural Earth](https://www.naturalearthdata.com/) (public domain).
- Which sources may be used and how: [SOURCES_AUDIT.md](SOURCES_AUDIT.md) (in Russian for now).

## License

Code: [MIT](LICENSE). The license covers the code only, not the data you download with it.
