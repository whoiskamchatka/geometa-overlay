# GeoMeta Overlay

[![tests](https://github.com/whoiskamchatka/geometa-overlay/actions/workflows/ci.yml/badge.svg)](https://github.com/whoiskamchatka/geometa-overlay/actions/workflows/ci.yml)

A Windows overlay for studying GeoGuessr metas. Press a hotkey on a Street View screen and it
shows the likely country, region and nearest town, a map with the estimated location, and the
visual clues (bollards, plates, poles, road markings) that support the answer.

**Features**

- Three precision levels: country, region, city.
- Works with a Claude subscription (via Claude Code), the Anthropic API, any OpenAI-compatible
  API (OpenAI, Gemini, OpenRouter, Groq) or a local model (Ollama, LM Studio).
- Explainable output: every answer lists the clues it is based on.
- Token and cost tracking per analysis.
- Measured performance: ~3.8 s median, 75–80% top-1 country accuracy
  (Claude Sonnet, low effort).

**Fair use.** This is a study and review tool. Using it in ranked or competitive GeoGuessr
games is cheating. Use it on Google Maps, in practice sessions, or to review a round after
you have guessed.

## Quick start

Requirements: Windows 10/11, Python 3.10+ and one AI provider (see [below](#ai-providers)).

```powershell
git clone https://github.com/whoiskamchatka/geometa-overlay.git
cd geometa-overlay
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[all]"
geometa init-config
```

Download the metas and build the clue catalog (once; `build-features` uses Claude Code):

```powershell
geometa scrape --source geometas --images
geometa build-features
```

Start the overlay:

```powershell
geometa run
```

| Key | Action |
|---|---|
| F8 | Analyze the screen |
| F9 | Hide the overlay |
| Ctrl+Shift+F8 | Quit |

## AI providers

Pick a provider and model for each stage in `config.toml`. Keys go into `.env`
(see [.env.example](.env.example)), never into the config.

| Provider | What you need | Example model |
|---|---|---|
| `claude_code` *(default)* | Claude subscription + [Claude Code](https://docs.claude.com/en/docs/claude-code) signed in | `sonnet` |
| `anthropic` | `ANTHROPIC_API_KEY` | `claude-sonnet-5-5` |
| `openai` | `OPENAI_API_KEY` | any vision model |
| `gemini` | `GEMINI_API_KEY` | any vision model |
| `openrouter` | `OPENROUTER_API_KEY` | any vision model |
| `groq` | `GROQ_API_KEY` | any vision model |
| `ollama` / `lmstudio` | a local vision model | any vision model |

Any other OpenAI-compatible server works too — add it under `[providers.<name>]`.

```toml
[eyes]                      # stage 1: spots the metas
provider = "anthropic"
model = "claude-haiku-5-5"

[locate]                    # stage 2: puts the dot on the map
provider = "anthropic"
model = "claude-sonnet-5-5"
```

Check what's in effect (and whether your keys are found) with `geometa config`.

## Precision and speed

| `level` | Shows | Model calls |
|---|---|---|
| `country` | country | 1 |
| `region` | country + state / province | 2 |
| `city` *(default)* | country, region, nearest town | 2 |

| `speed` | How | Trade-off |
|---|---|---|
| `eco`, `balanced` *(default)* | stages one after another | more accurate |
| `fast`, `max` | stages at the same time | faster, more tokens |

Set them in `config.toml`, save combinations as presets, or override for one run:

```powershell
geometa run --level country --speed fast
geometa run --preset city_api
```

## Commands

| Command | What it does |
|---|---|
| `geometa run` | Start the overlay |
| `geometa analyze shot.png` | Analyze image files in the console |
| `geometa eval` | Measure accuracy, time and tokens |
| `geometa scrape` | Download metas (Plonk It, geometas) |
| `geometa build-features` | Build the clue catalog from the metas |
| `geometa config` | Show the settings in effect |
| `geometa init-config` | Create `config.toml` |

<details>
<summary>Measuring accuracy</summary>

```powershell
geometa eval --metas 30                    # 30 random meta images (optimistic)
geometa eval                               # your screenshots in eval/<Country>/*.png
geometa eval --provider anthropic --model claude-haiku-5-5 --label haiku
```

Reports top-1 / top-3 country accuracy, time per stage and tokens per image. Add
`eval/labels.csv` (`file,lat,lon`) to also get the distance in km and approximate
GeoGuessr points.

</details>

<details>
<summary>How it works</summary>

1. Capture. A screenshot of the active screen. In Google Maps the address bar (the URL has
   coordinates), the address card and the minimap are blacked out first —
   `data/last_shot.jpg` is exactly what the AI sees.
2. Eyes. The model checks the screenshot against the catalog of visual features (`data/features.json`) and
   reports what it sees, plus driving side and scripts.
3. Scoring. Plain Python turns those features into country probabilities: hard filters
   (driving side, script) plus weighted features. Deterministic and explainable.
4. Locate. A second call puts the photo on the map (up to 3 spots with place names), using
   the likely countries as a hint.
5. Final answer. The country shown is the one the main dot actually lies in, so the
   country and the dot never disagree.
6. Overlay. The country map is drawn locally from Natural Earth outlines — no tokens.

</details>

<details>
<summary>Project layout</summary>

| Path | Purpose |
|---|---|
| `geometa_overlay/cli.py` | the `geometa` command |
| `geometa_overlay/settings.py` | config.toml, presets, .env, hotkeys |
| `geometa_overlay/providers/` | Claude Code, Anthropic API, OpenAI-compatible |
| `geometa_overlay/analyzer.py` | both model stages + final merge |
| `geometa_overlay/scoring.py` | country scoring from detected features |
| `geometa_overlay/capture.py` | screenshot + masking the Maps UI |
| `geometa_overlay/overlay.py` | click-through topmost panel |
| `geometa_overlay/sources/` | polite downloader + data adapters |
| `tests/` | `pytest`, no network or API calls |

</details>

## Data and licenses

The repository ships no scraped data — you download the metas yourself, for personal,
non-commercial use. The scrapers respect `robots.txt`, pause between requests and never get
around bot protection.

- [Plonk It](https://www.plonkit.net/) — CC BY-NC-SA 4.0
- [geometas.com](https://geometas.com/) — imports from Plonk It and
  [The Digital Labyrinth](https://somerandomstuff1.wordpress.com/2019/02/08/geoguessr-the-top-tips-tricks-and-techniques/)
- [Natural Earth](https://www.naturalearthdata.com/) — country outlines, public domain

Anything built from Plonk It data and shared must stay CC BY-NC-SA 4.0.

## Roadmap

Planned: better city accuracy, separate speed and accuracy controls with live estimates of
time, accuracy and token cost, an interactive map, and a training mode.

## License

Code: [MIT](LICENSE). The license covers the code, not the data you download with it.
