import os

import pytest

from geometa_overlay.cli import _overrides, build_parser
from geometa_overlay.settings import (MOD_CONTROL, MOD_SHIFT, SettingsError, load_dotenv, load_settings,
                                      parse_hotkey)

CONFIG = """
level = "region"
speed = "eco"

[eyes]
provider = "my_server"
model = "llava"

[providers.my_server]
type = "openai_compat"
base_url = "http://localhost:8000/v1"
api_key_env = ""

[presets.quick]
level = "country"
speed = "fast"

[[capture.masks]]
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
    assert (s.level, s.speed, s.accuracy) == ("city", 3, 3)
    assert s.eyes.provider == "claude_code" and s.eyes.model == "sonnet"
    assert s.data_dir == (tmp_path / "data").resolve()
    assert s.use_locate and not s.plan.parallel


def test_config_file_and_custom_provider(tmp_path):
    s = load_settings(write(tmp_path, CONFIG))
    assert (s.level, s.speed) == ("region", 2)  # the old name "eco" still works
    assert s.eyes.provider == "my_server" and s.eyes.effort == "low"  # effort kept from defaults
    prof = s.provider("my_server")
    assert prof.type == "openai_compat" and prof.base_url.endswith(":8000/v1")
    assert s.provider("ollama").base_url.startswith("http://localhost:11434")  # built-ins still there
    assert len(s.capture.masks) == 1 and s.capture.masks[0].width is None


def test_preset_then_command_line_wins(tmp_path):
    p = write(tmp_path, CONFIG)
    s = load_settings(p, {"preset": "quick"})
    assert (s.level, s.speed, s.preset) == ("country", 4, "quick")
    assert not s.use_locate
    s = load_settings(p, {"preset": "quick", "level": "city", "accuracy": "5"})
    assert s.level == "city" and s.speed == 4 and s.accuracy == 5 and s.plan.parallel


def test_errors(tmp_path):
    with pytest.raises(SettingsError, match="unknown preset"):
        load_settings(write(tmp_path, CONFIG), {"preset": "nope"})
    with pytest.raises(SettingsError, match="unknown provider"):
        load_settings(write(tmp_path, '[eyes]\nprovider = "nope"\nmodel = "x"\n'))
    with pytest.raises(SettingsError, match="level must be"):
        load_settings(write(tmp_path, 'level = "planet"\n'))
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
    a = build_parser().parse_args(["analyze", "x.png", "--level", "country", "--provider", "anthropic",
                                   "--model", "claude-haiku-5-5", "--locate-model", "claude-opus-5-5"])
    o = _overrides(a)
    assert o["level"] == "country"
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


def test_save_choices_keeps_the_rest(tmp_path):
    from geometa_overlay.settings import save_choices
    p = write(tmp_path, '# my settings\nlevel = "region"  # comment\nspeed = 2\n\n[eyes]\nmodel = "opus"\n')
    save_choices(p, {"level": "city", "speed": 5, "accuracy": 4})
    text = p.read_text(encoding="utf-8")
    assert text.startswith("# my settings\n")
    assert 'level = "city"' in text and "speed = 5" in text and "accuracy = 4" in text
    assert text.index("accuracy = 4") < text.index("[eyes]") and 'model = "opus"' in text
    s = load_settings(p)
    assert (s.level, s.speed, s.accuracy, s.eyes.model) == ("city", 5, 4, "opus")
    fresh = tmp_path / "new" / "config.toml"
    fresh.parent.mkdir()
    save_choices(fresh, {"speed": 1})
    assert load_settings(fresh).speed == 1
