"""Command line: `geometa <command>` (or `python -m geometa_overlay <command>`)."""
from __future__ import annotations

import argparse
import asyncio
import shutil
import sys
from pathlib import Path

from . import __version__
from .settings import LEVELS, SPEEDS, Settings, SettingsError, load_settings

ROOT = Path(__file__).resolve().parent.parent


def _common(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("settings (override config.toml)")
    g.add_argument("--config", help="path to config.toml (default: ./config.toml)")
    g.add_argument("--preset", help="one of the [presets.*] in config.toml")
    g.add_argument("--level", choices=LEVELS)
    g.add_argument("--speed", choices=SPEEDS, help="tokens <-> speed slider")
    g.add_argument("--provider", help="provider for both stages (claude_code, anthropic, openai, ...)")
    g.add_argument("--model", help="model for both stages")
    g.add_argument("--effort", help="effort for both stages (low, medium, high)")
    for stage in ("eyes", "locate"):
        g.add_argument(f"--{stage}-provider", dest=f"{stage}_provider", help=argparse.SUPPRESS)
        g.add_argument(f"--{stage}-model", dest=f"{stage}_model", help=argparse.SUPPRESS)


def _overrides(a: argparse.Namespace) -> dict:
    o: dict = {}
    for key in ("preset", "level", "speed"):
        if getattr(a, key, None):
            o[key] = getattr(a, key)
    for stage in ("eyes", "locate"):
        s = {}
        for key in ("provider", "model", "effort"):
            v = getattr(a, f"{stage}_{key}", None) or getattr(a, key, None)
            if v:
                s[key] = v
        if s:
            o[stage] = s
    return o


def settings_from(a: argparse.Namespace) -> Settings:
    return load_settings(getattr(a, "config", None), _overrides(a))


def cmd_run(a):
    from . import app
    app.run(settings_from(a))


def cmd_analyze(a):
    from .analyzer import Analyzer, print_final

    async def go():
        an = Analyzer(settings_from(a))
        an.prewarm()
        print(an.label)
        try:
            for p in a.images:
                print(p)
                print_final(await an.run(p))
        finally:
            await an.close()

    asyncio.run(go())


def cmd_eval(a):
    from . import evaluate
    evaluate.run(settings_from(a), Path(a.eval_dir), a.metas, a.seed, a.label)


def cmd_scrape(a):
    from . import sources
    s = settings_from(a)
    names = sources.SOURCES if a.source == "all" else (a.source,)
    only = [x for x in (a.only or "").split(",") if x.strip()] or None
    for name in names:
        sources.scrape(name, s.data_dir, images=a.images, only=only)


def cmd_build_features(a):
    from .tools import build_features
    build_features.run(settings_from(a).data_dir, a.categories)


def cmd_build_maps(a):
    from .tools import build_maps
    build_maps.run(settings_from(a).data_dir)


def cmd_init_config(a):
    dest = Path(a.path)
    if dest.exists() and not a.force:
        raise SystemExit(f"{dest} already exists (use --force to overwrite)")
    shutil.copyfile(ROOT / "config.example.toml", dest)
    print(f"wrote {dest} — edit it, then run `geometa run`")


def cmd_config(a):
    s = settings_from(a)
    print(f"config:   {s.config_path or '(defaults, no config.toml)'}")
    print(f"preset:   {s.preset or '-'}")
    print(f"level:    {s.level}    speed: {s.speed}    point: {s.point_strategy}")
    for name, st in (("eyes", s.eyes), ("locate", s.locate)):
        prof = s.provider(st.provider)
        key = ""
        if prof.api_key_env:
            key = f"  key {prof.api_key_env}: {'set' if prof.api_key() else 'NOT SET'}"
        used = "" if name == "eyes" or s.use_locate else "  (not used on the country level)"
        print(f"{name + ':':9} {st.provider} ({prof.type}) model={st.model} effort={st.effort or '-'}"
              f" thinking={st.thinking}{key}{used}")
    print(f"hotkeys:  " + ", ".join(f"{k}={v.text}" for k, v in s.hotkeys.items()))
    print(f"data dir: {s.data_dir}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="geometa", description="GeoMeta Overlay — Street View trainer and analyzer")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", metavar="<command>")

    r = sub.add_parser("run", help="start the overlay (hotkeys)")
    _common(r)
    r.set_defaults(func=cmd_run)

    r = sub.add_parser("analyze", help="analyze image files from the console")
    r.add_argument("images", nargs="+")
    _common(r)
    r.set_defaults(func=cmd_analyze)

    r = sub.add_parser("eval", help="accuracy / speed / token check")
    r.add_argument("--metas", type=int, default=0, help="add N random geometas meta images")
    r.add_argument("--seed", type=int, default=7)
    r.add_argument("--label", default="", help="save per-image results to <data_dir>/eval_<label>.json")
    r.add_argument("--eval-dir", default="eval", help="folder with <Country>/*.png and labels.csv")
    _common(r)
    r.set_defaults(func=cmd_eval)

    r = sub.add_parser("scrape", help="download metas from the sources (see SOURCES_AUDIT.md)")
    r.add_argument("--source", default="all", choices=["all", "plonkit", "geometas"])
    r.add_argument("--images", action="store_true", help="also download the images into the local cache")
    r.add_argument("--only", help="plonkit: comma-separated guide slugs, e.g. poland,japan")
    r.add_argument("--config", help="path to config.toml")
    r.set_defaults(func=cmd_scrape)

    r = sub.add_parser("build-features", help="metas -> feature catalog data/features.json (Claude Code)")
    r.add_argument("categories", nargs="*", help="rebuild only these meta categories")
    r.add_argument("--config", help="path to config.toml")
    r.set_defaults(func=cmd_build_features)

    r = sub.add_parser("build-maps", help="Natural Earth -> country outlines")
    r.add_argument("--config", help="path to config.toml")
    r.set_defaults(func=cmd_build_maps)

    r = sub.add_parser("init-config", help="write config.toml from config.example.toml")
    r.add_argument("path", nargs="?", default="config.toml")
    r.add_argument("--force", action="store_true")
    r.set_defaults(func=cmd_init_config)

    r = sub.add_parser("config", help="show the settings in effect")
    _common(r)
    r.set_defaults(func=cmd_config)
    return p


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    a = parser.parse_args(argv)
    if not getattr(a, "func", None):
        parser.print_help()
        return
    try:
        a.func(a)
    except SettingsError as e:
        sys.exit(f"config error: {e}")
    except FileNotFoundError as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        pass
