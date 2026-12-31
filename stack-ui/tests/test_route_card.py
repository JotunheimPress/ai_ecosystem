"""The router card's provider buttons and the hosted route's wording (S-10).
Needs wapyt to import the dashboard; skipped whole in a venv without it.

    .venv/bin/python -m pytest -q tests
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "appcode"))

pytest.importorskip("wapyt")
from ui import dashboard  # noqa: E402


from ui import dashboard  # noqa: E402


def _card(ov: dict):
    c = dashboard._Cards.__new__(dashboard._Cards)
    c.ov = ov
    c.app = type("A", (), {"busy": False})()
    return c


ROUTER = {"name": "router", "label": "Hermes", "up": True, "port": 5001, "desc": "Routes text"}
PROVIDERS = [
    {"name": "openrouter", "label": "OpenRouter", "has_key": True, "model": "thedrummer/cydonia-24b-v4.1"},
    {"name": "nanogpt", "label": "NanoGPT", "has_key": False, "model": None},
]


def test_local_card_offers_keyed_providers_only():
    ov = {"route": {"where": "local", "text": "koboldcpp-local:5001"},
          "providers": PROVIDERS}
    html = _card(ov)._router(ROUTER)
    assert 'data-act="route_text_openrouter"' in html
    assert 'Route text to OpenRouter' in html
    assert 'data-act="route_text_nanogpt"' not in html      # no key, not offered
    assert 'data-act="route_text_halo"' in html             # halo.env names another box


def test_halo_button_hidden_when_this_machine_is_the_box():
    # The appliance itself must not offer routing to itself: the Halo hop from the
    # Halo would point the router's text upstream at the very same router.
    route = {"where": "local", "text": "koboldcpp-local:5001", "halo": "self"}
    html = _card({"route": route, "providers": PROVIDERS})._router(ROUTER)
    assert 'data-act="route_text_halo"' not in html
    assert 'data-act="route_text_local"' not in html        # local is the current target


def test_halo_button_hidden_when_no_halo_env_exists():
    # No halo.env, nowhere to route: no button, rather than one that errors on click.
    route = {"where": "local", "text": "koboldcpp-local:5001", "halo": "none"}
    html = _card({"route": route, "providers": PROVIDERS})._router(ROUTER)
    assert 'data-act="route_text_halo"' not in html


def test_halo_button_offered_when_halo_env_names_another_machine():
    route = {"where": "local", "text": "koboldcpp-local:5001", "halo": "ready"}
    html = _card({"route": route, "providers": PROVIDERS})._router(ROUTER)
    assert 'data-act="route_text_halo"' in html


def test_halo_button_assumed_ready_when_an_older_stack_omits_the_field():
    # Version skew, mid-upgrade: an older stack's route block carries no halo state;
    # the card keeps the old behaviour (button shown) rather than dropping the offer.
    route = {"where": "local", "text": "koboldcpp-local:5001"}
    html = _card({"route": route, "providers": PROVIDERS})._router(ROUTER)
    assert 'data-act="route_text_halo"' in html


def test_openrouter_card_says_so_and_offers_the_way_back():
    ov = {"route": {"where": "openrouter", "text": "koboldcpp-local:5001",
                    "via": "oracle-local:5001"}, "providers": PROVIDERS}
    html = _card(ov)._router(ROUTER)
    assert 'served by OpenRouter (thedrummer/cydonia-24b-v4.1)' in html
    assert 'data-act="route_text_local"' in html
    assert 'data-act="route_text_openrouter"' not in html   # already there


def test_no_providers_with_a_key_offers_no_provider_button():
    ov = {"route": {"where": "local", "text": "koboldcpp-local:5001"}, "providers": []}
    html = _card(ov)._router(ROUTER)
    assert "route_text_openrouter" not in html


def test_two_keyed_providers_both_offered():
    two = [PROVIDERS[0], {"name": "nanogpt", "label": "NanoGPT", "has_key": True, "model": "n/1"}]
    ov = {"route": {"where": "local", "text": "koboldcpp-local:5001"}, "providers": two}
    html = _card(ov)._router(ROUTER)
    assert 'data-act="route_text_openrouter"' in html and 'data-act="route_text_nanogpt"' in html


def test_the_confirm_text_names_the_provider_and_the_bill():
    assert "Send all text to OpenRouter?" in dashboard._CONFIRM[("route_text_openrouter", "")]
    assert "bills each request to your key" in dashboard._CONFIRM[("route_text_openrouter", "")]


def test_kobold_card_names_the_hosted_route_not_halo():
    ov = {"route": {"where": "openrouter", "text": "koboldcpp-local:5001",
                    "via": "oracle-local:5001"}, "providers": PROVIDERS}
    a = {"name": "koboldcpp", "label": "KoboldCPP", "up": True, "port": 5001, "desc": "LLM"}
    html = _card(ov)._kobold_body(a, {"loaded": "Qwen3.5-9B"}, {"state": "up"}, True, "openrouter")
    assert "Served by" in html and "OpenRouter" in html
    assert "thedrummer/cydonia-24b-v4.1" in html
    assert "Halo" not in html


def test_kobold_card_keeps_halo_wording_for_halo():
    ov = {"route": {"where": "halo", "text": "halo.lan:5001"}, "providers": PROVIDERS}
    a = {"name": "koboldcpp", "label": "KoboldCPP", "up": True, "port": 5001, "desc": "LLM"}
    html = _card(ov)._kobold_body(a, {"text_route": "halo.lan:5001"}, {"state": "up"}, True, "halo")
    assert "Halo" in html and "halo.lan:5001" in html
