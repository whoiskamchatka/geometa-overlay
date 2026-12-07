# GeoMeta Overlay

[![tests](https://github.com/whoiskamchatka/geometa-overlay/actions/workflows/ci.yml/badge.svg)](https://github.com/whoiskamchatka/geometa-overlay/actions/workflows/ci.yml)

A Windows overlay for studying GeoGuessr metas. Press a hotkey on a Street View screen and it
shows the likely country, region and nearest town, a map with the estimated location, and the
visual clues (bollards, plates, poles, road markings) that support the answer.

**Features**

- Every answer: country, region, nearest town and a dot on the map, plus what the AI saw
  item by item (Google car, road lines, bollards, poles, signs, sun), far and blurry things
  included.
- A "meta only" mode: the answer comes only from the meta catalog, without the AI's own guess.
- Separate speed and accuracy sliders; time, accuracy and tokens are shown as five levels in
  green / yellow / red for every combination.
- Works with a Claude subscription (via Claude Code), the Anthropic API, any OpenAI-compatible
  API (OpenAI, Gemini, OpenRouter, Groq) or a local model (Ollama, LM Studio).
- Explainable output: every answer lists the clues it is based on.
- Token and cost tracking per analysis.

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

This creates `config.toml` (settings) and `.env` (API keys). With a Claude subscription
nothing needs to change; for an API, paste the key into `.env` and set `provider` in
`config.toml`.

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
| Ctrl+F8 | Settings: meta only, speed and accuracy |
| Ctrl+Shift+F8 | Quit |

## AI providers

Pick a provider and model in `config.toml`. If the provider needs an API key, paste it into
the `.env` file in the same folder (`geometa init-config` creates both), for example
`ANTHROPIC_API_KEY=sk-ant-...`. Keys never go into `config.toml`.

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
provider = "anthropic"
model = "claude-sonnet-5-5"
```

The two steps of the analysis (`[eyes]` finds the clues, `[locate]` places the dot) can
also use different models; see the Advanced part of `config.toml`.

Check what's in effect (and whether your keys are found) with `geometa config`.

## Meta only, speed and accuracy

The metas are always inspected. Every answer starts with a checklist — Google car, road and
lines, bollards, poles, signs and plates, language, sun and shadows, landscape — and the model
has to mention things even when they are small, far away or blurry (on NMPZ a pole in the
distance is often all there is). The overlay shows it under "Seen". With a visible compass, the
side of the sky the sun is on counts as a hemisphere meta.

**Meta only** (a checkbox in the settings window, `meta_only = true` in `config.toml`, or
`--meta-only`): the answer comes only from the meta catalog. One request carries the whole
screenshot and four enlarged parts of it (centre, far distance, left, right) as five images,
so the catalog is sent once (~40k tokens), and the AI's own impression is left out. You get
the country and the metas behind it, but no region, town or dot: the catalog has
country-level metas only. The sliders do not apply. It is weaker on frames with few metas.

**Normal mode**: the AI may use everything it knows. Two sliders, 1 to 5 each, decide how much
work goes into it. Accuracy decides how much is done and how closely it looks (tokens grow
fast), speed decides how many rounds run one after another and how long the model may think
(time grows fast).

| Accuracy | What is done | Tokens* |
|---|---|---|
| 1 rough | small model, one look at a small picture | ~4k |
| 2 light | main model, the whole photo + the zoomed centre | ~10k |
| 3 normal | main model, the meta catalog + whole photo + zoomed centre | ~45k |
| 4 careful | main model, the catalog on whole / centre / far distance, four looks | ~110k |
| 5 maximum | strong model, the catalog on five parts, six looks | ~190k |

| Speed | How it is done | Time* |
|---|---|---|
| 5 fastest | one round, everything at the same time | ~2.5 s |
| 4 fast | two rounds: the catalog first, its hint goes to the map spot | ~3.5 s |
| 3 normal | three rounds: + a second, closer look at the answer | ~8 s |
| 2 slow | three rounds, the model thinks hard | ~13 s |
| 1 slowest | four rounds (two second looks), the model thinks hard | ~20 s |

\* Measured with Claude Code at accuracy 3 and on the fast side; other positions are estimated
from the same measurements. Without the catalog (accuracy 1-2) the extra rounds are second
looks, so slow + rough is slower than it sounds. The meta catalog
is ~30k tokens on its own, so it only comes in from accuracy 3. Several looks run at the same
time, so they cost tokens, not time: fast and accurate is possible, it just uses many tokens.

Press Ctrl+F8 to open the settings window. While you move the sliders it shows time,
accuracy and tokens as five levels each, in green / yellow / red. Every answer in the overlay
shows the time and tokens it really took.

```powershell
geometa run --speed 5 --accuracy 2          # one run, without changing config.toml
geometa run --meta-only                     # only the meta catalog
geometa sliders                             # the 5 x 5 table of levels
```

Settings can also be saved as presets in `config.toml` (`geometa run --preset careful`).

## Commands

| Command | What it does |
|---|---|
| `geometa run` | Start the overlay |
| `geometa analyze shot.png` | Analyze image files in the console |
| `geometa eval` | Measure accuracy, time and tokens |
| `geometa sliders` | Time, accuracy and tokens for every slider position |
| `geometa scrape` | Download metas (Plonk It, geometas) |
| `geometa build-features` | Build the clue catalog from the metas |
| `geometa config` | Show the settings in effect |
| `geometa init-config` | Create `config.toml` (settings) and `.env` (API keys) |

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

1. Capture. A screenshot of the screen, as it is. The models are told to ignore browser tabs,
   the address bar and the Google Maps controls and to judge only by the street-level photo.
   `data/last_shot.jpg` is exactly what the AI sees.
2. Eyes. The model checks the screenshot against the catalog of visual features (`data/features.json`) and
   reports what it sees, plus driving side and scripts.
3. Scoring. Plain Python turns those features into country probabilities: hard filters
   (driving side, script) plus weighted features. Deterministic and explainable.
4. Locate. A second call puts the photo on the map (up to 3 spots with place names), using
   the likely countries as a hint. At high speed it runs at the same time as step 2; at high
   accuracy several calls look at the photo in different ways and their answers are merged.
5. Second look. When the spot is uncertain (and the sliders allow it), a stronger pass
   re-checks the first answer.
6. Final answer. The country shown is the one the main dot actually lies in, so the
   country and the dot never disagree.
7. Overlay. The country map is drawn locally from Natural Earth outlines — no tokens.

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
| `geometa_overlay/capture.py` | screenshot of the screen |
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

Planned: tests on real screenshots with exact spots, better city accuracy, an
interactive map, and a training mode.

## License

Code: [MIT](LICENSE). The license covers the code, not the data you download with it.
