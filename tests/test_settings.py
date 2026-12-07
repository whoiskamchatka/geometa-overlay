import os

import pytest

from geometa_overlay.cli import _overrides, build_parser
from geometa_overlay.settings import (MOD_CONTROL, MOD_SHIFT, SettingsError, load_dotenv, load_settings,
                                      parse_hotkey)

CONFIG = """
level = "region"   # old key: ignored, the spot is always found
speed = "eco"

[eyes]
provider = "my_server"
model = "llava"

[providers.my_server]
type = "openai_compat"
base_url = "http://localhost:8000/v1"
api_key_env = ""

[presets.quick]
speed = "fast"
accuracy = 2

[capture]
mode = "window"
browser_bar = 125   # old key: ignored

[[capture.masks]]   # old table: ignored
corner = "bottom-left"
width = "full"
height = 40
"""


def write(tmp_path, text):
    p = tmp_path / "config.toml"
    p.write_text(text, encoding="utf-8")
    return p


def test_defaults_without_config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    s = load_settings()
    assert s.config_path is None
    assert (s.speed, s.accuracy) == (3, 3)
    assert s.eyes.provider == "claude_code" and s.eyes.model == "sonnet"
    assert s.data_dir == (tmp_path / "data").resolve()
    assert not s.plan.parallel


def test_config_file_and_custom_provider(tmp_path):
    s = load_settings(write(tmp_path, CONFIG))
    assert s.speed == 2  # the old name "eco" still works
    assert s.eyes.provider == "my_server" and s.eyes.effort == "low"  # effort kept from defaults
    prof = s.provider("my_server")
    assert prof.type == "openai_compat" and prof.base_url.endswith(":8000/v1")
    assert s.provider("ollama").base_url.startswith("http://localhost:11434")  # built-ins still there
    assert s.capture.mode == "window" and s.capture.save_last_shot   # old capture keys are ignored


def test_preset_then_command_line_wins(tmp_path):
    p = write(tmp_path, CONFIG)
    s = load_settings(p, {"preset": "quick"})
    assert (s.speed, s.accuracy, s.preset) == (4, 2, "quick")
    s = load_settings(p, {"preset": "quick", "accuracy": "5"})
    assert s.speed == 4 and s.accuracy == 5 and s.plan.votes == 6
    s = load_settings(p, {"meta_only": True})
    assert s.meta_only and s.plan.meta_only


def test_errors(tmp_path):
    with pytest.raises(SettingsError, match="unknown preset"):
        load_settings(write(tmp_path, CONFIG), {"preset": "nope"})
    with pytest.raises(SettingsError, match="unknown provider"):
        load_settings(write(tmp_path, '[eyes]\nprovider = "nope"\nmodel = "x"\n'))
    with pytest.raises(SettingsError, match="unknown keys"):
        load_settings(write(tmp_path, '[providers.x]\ntype = "openai_compat"\nbase_ur = "typo"\n'))


def test_hotkeys():
    assert parse_hotkey("F8").vk == 0x77 and parse_hotkey("F8").mods == 0
    hk = parse_hotkey("Ctrl+Shift+F8")
    assert hk.mods == MOD_CONTROL | MOD_SHIFT and hk.vk == 0x77
    assert parse_hotkey("Alt+g").vk == ord("G")
    with pytest.raises(SettingsError):
        parse_hotkey("Hyper+F8")
    with pytest.raises(SettingsError):
        parse_hotkey("F99")


def test_dotenv_skips_empty_and_keeps_existing(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_TEST_KEEP", "env")
    monkeypatch.delenv("GM_TEST_EMPTY", raising=False)
    monkeypatch.delenv("GM_TEST_NEW", raising=False)
    (tmp_path / ".env").write_text("GM_TEST_KEEP=file\nGM_TEST_EMPTY=\nexport GM_TEST_NEW='x y'\n# c\n", encoding="utf-8")
    load_dotenv(tmp_path / ".env")
    assert os.environ["GM_TEST_KEEP"] == "env"
    assert "GM_TEST_EMPTY" not in os.environ
    assert os.environ["GM_TEST_NEW"] == "x y"
    monkeypatch.delenv("GM_TEST_NEW")


def test_cli_overrides():
    a = build_parser().parse_args(["analyze", "x.png", "--speed", "5", "--provider", "anthropic",
                                   "--model", "claude-haiku-5-5", "--locate-model", "claude-opus-5-5"])
    o = _overrides(a)
    assert o["speed"] == "5"
    assert o["eyes"] == {"provider": "anthropic", "model": "claude-haiku-5-5"}
    assert o["locate"] == {"provider": "anthropic", "model": "claude-opus-5-5"}


def test_slider_errors(tmp_path):
    with pytest.raises(SettingsError, match="speed must be 1..5"):
        load_settings(write(tmp_path, "speed = 7\n"))
    with pytest.raises(SettingsError, match="accuracy must be 1..5"):
        load_settings(write(tmp_path, 'accuracy = "max"\n'))


def test_tier_models(tmp_path):
    s = load_settings(write(tmp_path, CONFIG + '\n[locate]\nstrong_model = "my-big"\n'))
    assert s.stage_for("locate", "fast").model == "haiku"        # claude_code default
    assert s.stage_for("locate", "strong").model == "my-big"     # own choice wins
    assert s.stage_for("eyes", "fast").model == "llava"          # unknown provider: keep the model
    assert s.stage_for("locate", "base", "medium").effort == "medium"


def test_meta_only_in_config_and_saved(tmp_path):
    from geometa_overlay.settings import save_choices
    p = write(tmp_path, "meta_only = true\n")
    assert load_settings(p).meta_only
    save_choices(p, {"meta_only": False})
    assert "meta_only = false" in p.read_text(encoding="utf-8") and not load_settings(p).meta_only
    with pytest.raises(SettingsError, match="meta_only must be true or false"):
        load_settings(write(tmp_path, 'meta_only = "maybe"\n'))
    a = build_parser().parse_args(["analyze", "x.png", "--meta-only"])
    assert _overrides(a)["meta_only"] is True
    assert "meta_only" not in _overrides(build_parser().parse_args(["analyze", "x.png"]))


def test_save_choices_keeps_the_rest(tmp_path):
    from geometa_overlay.settings import save_choices
    p = write(tmp_path, '# my settings\nlevel = "region"  # comment\nspeed = 2\n\n[eyes]\nmodel = "opus"\n')
    save_choices(p, {"speed": 5, "accuracy": 4})
    text = p.read_text(encoding="utf-8")
    assert text.startswith("# my settings\n")
    assert "speed = 5" in text and "accuracy = 4" in text and "speed = 2" not in text
    assert text.index("accuracy = 4") < text.index("[eyes]") and 'model = "opus"' in text
    s = load_settings(p)
    assert (s.speed, s.accuracy, s.eyes.model) == (5, 4, "opus")
    fresh = tmp_path / "new" / "config.toml"
    fresh.parent.mkdir()
    save_choices(fresh, {"speed": 1})
    assert load_settings(fresh).speed == 1


def test_one_ai_for_both_steps(tmp_path):
    s = load_settings(write(tmp_path, 'provider = "anthropic"\nmodel = "claude-haiku-5-5"\n\n'
                                      '[locate]\nmodel = "claude-opus-5-5"\n'))
    assert (s.eyes.provider, s.eyes.model, s.eyes.effort) == ("anthropic", "claude-haiku-5-5", "low")
    assert (s.locate.provider, s.locate.model) == ("anthropic", "claude-opus-5-5")   # per-step override


def test_example_config_loads():
    from pathlib import Path
    s = load_settings(Path(__file__).parent.parent / "config.example.toml")
    assert (s.speed, s.accuracy, s.eyes.model) == (3, 3, "sonnet")
    assert s.capture.mode == "monitor" and "settings" in s.hotkeys


def test_init_config_writes_config_and_env_but_never_overwrites_env(tmp_path):
    from geometa_overlay.cli import main
    main(["init-config", str(tmp_path / "config.toml")])
    assert "accuracy = " in (tmp_path / "config.toml").read_text(encoding="utf-8")
    env = tmp_path / ".env"
    assert "ANTHROPIC_API_KEY=" in env.read_text(encoding="utf-8")
    env.write_text("ANTHROPIC_API_KEY=secret\n", encoding="utf-8")
    main(["init-config", str(tmp_path / "config.toml"), "--force"])
    assert env.read_text(encoding="utf-8") == "ANTHROPIC_API_KEY=secret\n"
