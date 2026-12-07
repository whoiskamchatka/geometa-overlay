# GeoMeta Overlay

A Street View trainer and analyzer for Windows. Press **F8** on a Street View screen and an
overlay shows the country, its map with a dot on the spot, the place name and the
**metas** (visual clues) that gave it away.

Works with the AI you have:

- **your Claude subscription** through Claude Code — no API key (default);
- **the Anthropic API** (Claude Sonnet / Opus / Haiku) with an API key;
- **any OpenAI-compatible API**: OpenAI, OpenRouter, Gemini, Groq — or a local model in
  Ollama / LM Studio.

> **Fair play.** This is a study and training tool. Using it during ranked or competitive
> GeoGuessr games is cheating and against GeoGuessr's rules. Use it on Google Maps, in
> practice, or to review rounds after you have guessed.

## How it works

1. **Eyes (model, checklist).** The model reports which catalog features it sees
   (`data/features.json`, built from community metas), plus driving side and scripts.
2. **Brain (Python, `scoring.py`).** Hard filters (driving side, script) + weighted features
   → country probabilities. Deterministic and explainable.
3. **Locate (second model call).** The model puts the photo on the map: up to 3 points
   (lat/lon) + place names, using the meta-scan countries as a hint.
4. **Final answer.** The map spot has priority: the country shown is the country the main
   dot actually lies in (point-in-polygon check), so the country and the dot never disagree.
5. **Overlay.** Country, its map (drawn locally from Natural Earth outlines — no tokens),
   places, clues, metas.

Before the screenshot goes to the model, the browser address bar (the URL contains
coordinates) and the Google Maps UI (address card, minimap) are blacked out.
`data/last_shot.jpg` is exactly what the model sees.

Typical speed with Claude Sonnet (low effort) via Claude Code: ~3.8 s median, 75–80% top-1
country accuracy on the meta-image eval.

## Requirements

- Windows 10/11 for the overlay (hotkeys, screen capture and the overlay use the Win32 API).
  The console commands (`analyze`, `eval`, `scrape`) also run elsewhere.
- Python 3.10+
- One AI provider:
  - Claude subscription + [Claude Code](https://docs.claude.com/en/docs/claude-code)
    installed and signed in, **or**
  - an API key (Anthropic, OpenAI, OpenRouter, Gemini, Groq), **or**
  - a local vision model in Ollama / LM Studio.

## Setup

```powershell
git clone <this repo>
cd geometa-overlay
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[all]"
geometa init-config          # writes config.toml — edit it to pick a provider and model
```

API keys go into a `.env` file next to `config.toml` (see `.env.example`) or into environment
variables — never into `config.toml`.

### Getting the data

The repository contains **no scraped data**. You download the metas yourself, for personal,
non-commercial use:

```powershell
geometa scrape --source geometas --images   # metas used by the current catalog
geometa build-features                      # metas -> data/features.json (uses Claude Code, Opus)
geometa scrape --source plonkit             # optional: Plonk It guides, used from v0.3/v0.4
```

The scrapers respect `robots.txt`, pause between requests, cache what they downloaded and
never get around bot protection. Which sources may be used and why: [SOURCES_AUDIT.md](SOURCES_AUDIT.md).

## Usage

```powershell
geometa run                       # the overlay: F8 analyze, F9 hide, Ctrl+Shift+F8 quit
geometa run --level country       # country only — one model call, fastest
geometa run --preset city_api     # a preset from config.toml
geometa analyze shot.png          # analyze files from the console
geometa config                    # show the settings in effect (and whether keys are set)
```

### Settings

Everything lives in `config.toml` (see [config.example.toml](config.example.toml)):

- **level** — what to find: `country`, `region`, `city`.
- **speed** — the tokens ↔ speed slider: `eco` / `balanced` run the two stages one after
  another (more accurate), `fast` / `max` run them at once (faster, more tokens).
- **[eyes] / [locate]** — provider, model, effort and thinking for each stage. Mix freely, e.g.
  a cheap fast model for the eyes and a strong one for the map.
- **[providers.\*]** — built-in profiles: `claude_code`, `anthropic`, `openai`, `openrouter`,
  `gemini`, `groq`, `ollama`, `lmstudio`. Add any OpenAI-compatible server.
- **[presets.\*]** — named sets of the above, picked with `preset = "..."` or `--preset`.
- hotkeys, screen masks, overlay timing, data folder.

Command-line flags (`--level`, `--speed`, `--provider`, `--model`, `--effort`, `--preset`)
override `config.toml` for one run.

### Accuracy check

```powershell
geometa eval --metas 30                         # 30 random meta images (optimistic)
geometa eval                                    # your screenshots in eval/<Country>/*.png
geometa eval --provider anthropic --model claude-haiku-5-5 --label haiku
```

Reports top-1 / top-3 country accuracy, time per stage and tokens per image. If you know the
exact spots, add `eval/labels.csv` (`file,lat,lon`, file relative to `eval/`) to also get the
distance in km and approximate GeoGuessr points.

## Project layout

| Path | Purpose |
|---|---|
| `geometa_overlay/cli.py` | the `geometa` command |
| `geometa_overlay/settings.py` | config.toml, presets, .env, hotkeys |
| `geometa_overlay/providers/` | Claude Code, Anthropic API, OpenAI-compatible |
| `geometa_overlay/analyzer.py` | both model stages + final merge |
| `geometa_overlay/scoring.py` | country scoring from detected features |
| `geometa_overlay/country_map.py` | country outline with dots, point-in-country lookup |
| `geometa_overlay/capture.py` | screenshot + blacking out the Google Maps UI |
| `geometa_overlay/overlay.py` | click-through topmost panel |
| `geometa_overlay/app.py` | hotkeys + threads |
| `geometa_overlay/evaluate.py` | accuracy / speed / token check |
| `geometa_overlay/sources/` | polite downloader + adapters (geometas, Plonk It) |
| `geometa_overlay/tools/` | feature catalog and country outline builders |
| `tests/` | `pytest` (no network, no API calls) |

## Roadmap

See [ROADMAP.md](ROADMAP.md) (in Russian for now): better city accuracy at the same speed, a
tokens ↔ speed slider with live time estimates, region level, an interactive map, a training
mode and an open meta database.

## Data sources and licenses

- Metas: [Plonk It](https://www.plonkit.net/) (CC BY-NC-SA 4.0) and
  [geometas.com](https://geometas.com/) (which imports from Plonk It and
  [The Digital Labyrinth](https://somerandomstuff1.wordpress.com/2019/02/08/geoguessr-the-top-tips-tricks-and-techniques/)).
  Data you download is for personal, non-commercial use and is not redistributed by this
  project. Anything built from Plonk It data and shared must stay CC BY-NC-SA 4.0.
- Country outlines: [Natural Earth](https://www.naturalearthdata.com/) (public domain).

## License

Code: [MIT](LICENSE). The license covers the code only, not the data you download with it.
