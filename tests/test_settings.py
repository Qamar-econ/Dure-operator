"""Settings files saved by an older version must not override the market rules of the profile."""
import json

from dure.config import SETTINGS_REV, Settings


def _stale(tmp_path, **over):
    s = Settings.for_profile("coffee-tl")
    j = json.loads(s.to_json())
    j.pop("rev")
    j["currency"], j["crop"] = "K", "soybean"
    j["guardrails"]["min_auction_kg"] = 5000.0
    j["phones"] = {"sell": {"serial": "abc", "port": 18765, "token": "t"}}
    j.update(over)
    f = tmp_path / "settings.json"
    f.write_text(json.dumps(j), encoding="utf-8")
    return f


def test_old_file_gets_current_rules_and_keeps_phones(tmp_path):
    s = Settings.load(_stale(tmp_path))
    assert s.currency == "$" and s.crop == "coffee"
    assert s.guardrails.min_auction_kg == 1500.0
    assert s.phones["sell"]["serial"] == "abc"
    assert s.rules_reset and s.rev == SETTINGS_REV


def test_saved_current_file_keeps_operator_edits(tmp_path):
    f = _stale(tmp_path)
    s = Settings.load(f)
    s.guardrails.min_auction_kg = 1800.0
    s.save(f)
    again = Settings.load(f)
    assert not again.rules_reset
    assert again.guardrails.min_auction_kg == 1800.0


def test_currency_follows_the_profile_even_in_a_current_file(tmp_path):
    f = tmp_path / "settings.json"
    s = Settings.for_profile("coffee-tl")
    s.currency = "K"
    s.save(f)
    assert Settings.load(f).currency == "$"
