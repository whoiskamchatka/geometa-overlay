import pytest

from geometa_overlay.settings import DEFAULTS, build_settings


@pytest.fixture
def features():
    """A tiny synthetic feature catalog."""
    return {
        "bollards.red_rect": {"id": "bollards.red_rect", "category": "Bollards", "look_for": "white bollard, red rectangle",
                              "countries": ["Poland"], "reliability": "strong"},
        "poles.shared": {"id": "poles.shared", "category": "Poles", "look_for": "concrete pole with holes",
                         "countries": ["Poland", "Germany", "Czech Republic", "Slovakia", "Hungary", "Austria"],
                         "reliability": "medium"},
        "plates.yellow_rear": {"id": "plates.yellow_rear", "category": "License Plate", "look_for": "yellow rear plate",
                               "countries": ["United Kingdom (UK)", "Netherlands"], "reliability": "strong"},
    }


@pytest.fixture
def settings(tmp_path):
    return build_settings(DEFAULTS, tmp_path)
