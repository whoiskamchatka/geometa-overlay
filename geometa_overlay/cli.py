"""Command line: `geometa <command>` (or `python -m geometa_overlay <command>`)."""
from __future__ import annotations

import argparse
import asyncio
import shutil
import sys
from pathlib import Path

from . import __version__
from .plan import ACCURACY_NAMES, SPEED_NAMES
from .settings import Settings, SettingsError, load_settings

ROOT = Path(__file__).resolve().parent.parent


def _common(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("settings (override config.toml)")
    g.add_argument("--config", help="path to config.toml (default: ./config.toml)")
    g.add_argument("--preset", help="one of the [presets.*] in config.toml")
    g.add_argument("--speed", help="speed slider 1..5 (5 = fastest)")
    g.add_argument("--accuracy", help="accuracy slider 1..5 (5 = most accurate)")
    g.add_argument("--meta-only", dest="meta_only", action="store_true", default=None,
                   help="answer only from the meta catalog (the sliders do not apply)")
    g.add_argument("--no-meta-only", dest="meta_only", action="store_false", help=argparse.SUPPRESS)
    g.add_argument("--provider", help="provider for both stages (claude_code, anthropic, openai, ...)")
    g.add_argument("--model", help="model for both stages")
    g.add_argument("--effort", help="effort for both stages (low, medium, high)")
    for stage in ("eyes", "locate"):
        g.add_argument(f"--{stage}-provider", dest=f"{stage}_provider", help=argparse.SUPPRESS)
        g.add_argument(f"--{stage}-model", dest=f"{stage}_model", help=argparse.SUPPRESS)


def _overrides(a: argparse.Namespace) -> dict:
    o: dict = {}
    for key in ("preset", "speed", "accuracy"):
        if getattr(a, key, None):
            o[key] = getattr(a, key)
    if getattr(a, "meta_only", None) is not None:
        o["meta_only"] = a.meta_only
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


def cmd_sliders(a):
    from . import estimate
    from .plan import make_plan
    s = settings_from(a)
    print("rows: speed, columns: accuracy; each cell: time / accuracy / tokens, 1 = least .. 5 = most")
    print("             " + "".join(f"{ac} {ACCURACY_NAMES[ac]}".ljust(12) for ac in range(1, 6)))
    for sp in range(1, 6):
        cells = []
        for ac in range(1, 6):
            o = estimate.outlook(sp, ac)
            mark = "*" if (sp, ac) == (s.speed, s.accuracy) else " "
            cells.append(f"{mark}{o.time} {o.accuracy} {o.tokens}".ljust(12))
        print(f"{sp} {SPEED_NAMES[sp]:<10} " + "".join(cells))
    print(f"* = current: {estimate.line(estimate.outlook(s.speed, s.accuracy))}")
    print(f"  {make_plan(s.speed, s.accuracy).summary}")
    print(f"meta only (--meta-only): {estimate.line(estimate.outlook(s.speed, s.accuracy, True))}"
          + ("   <- on in config.toml" if s.meta_only else ""))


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
    print(f"wrote {dest}: settings (speed, accuracy, which AI)")
    env = dest.parent / ".env"
    if env.exists():  # it may hold keys: never overwritten, not even with --force
        print(f"kept  {env}: your API keys")
    else:
        shutil.copyfile(ROOT / ".env.example", env)
        print(f"wrote {env}: paste your API key here (not needed for claude_code)")
    print("then run `geometa run`")


def cmd_config(a):
    s = settings_from(a)
    print(f"config:   {s.config_path or '(defaults, no config.toml)'}")
    print(f"preset:   {s.preset or '-'}")
    from . import estimate
    print(f"mode:     {'meta only (the sliders do not apply)' if s.meta_only else 'normal'}")
    print(f"speed:    {s.speed} ({SPEED_NAMES[s.speed]})    "
          f"accuracy: {s.accuracy} ({ACCURACY_NAMES[s.accuracy]})")
    print(f"plan:     {s.plan.summary}")
    print(f"expect:   {estimate.line(estimate.outlook(s.speed, s.accuracy, s.meta_only))}")
    for name, st in (("eyes", s.eyes), ("locate", s.locate)):
        prof = s.provider(st.provider)
        key = ""
        if prof.api_key_env:
            key = f"  key {prof.api_key_env}: {'set' if prof.api_key() else 'NOT SET'}"
        print(f"{name + ':':9} {st.provider} ({prof.type}) model={st.model} effort={st.effort or '-'}"
              f" thinking={st.thinking}{key}")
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
    r.add_argument("--metas", type=int, default=0, metavar="COUNT", help="also use COUNT random meta pictures, e.g. --metas 10")
    r.add_argument("--seed", type=int, default=7)
    r.add_argument("--label", default="", help="save per-image results to <data_dir>/eval_<label>.json")
    r.add_argument("--eval-dir", default="eval", help="folder with <Country>/*.png and labels.csv")
    _common(r)
    r.set_defaults(func=cmd_eval)

    r = sub.add_parser("sliders", help="what every speed / accuracy position gives")
    _common(r)
    r.set_defaults(func=cmd_sliders)

    r = sub.add_parser("scrape", help="download metas from the sources (Plonk It, geometas)")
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

    r = sub.add_parser("init-config", help="create config.toml (settings) and .env (API keys)")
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
