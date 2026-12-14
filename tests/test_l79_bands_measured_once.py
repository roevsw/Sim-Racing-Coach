"""LOCAL FIX L79 (rig 2026-12-11): a measured road band is kept packed, and comes back the same.

After one new drive the warm-up measured 125 bands of which 24 were different: they shared the app's
byte cache with the laps' traces and were thrown out between drives.
"""

from __future__ import annotations

from pathlib import Path

from analysis import track_limits as limits


def _band(**changes):
    fields = dict(folder=Path("drive"), reference=3, grid=(0.0, 2.0, 4.0), x_m=(1.5, None, -0.0),
                  z_m=(0.1 + 0.2, None, 1e-300), heading=(0.0, 1.0, 2.0), low=(-3.0, None, -2.5),
                  high=(None, None, 4.25), laps=(2, 3))
    return limits.Band(**{**fields, **changes})


def test_a_band_comes_back_number_for_number():
    limits.forget()
    band = _band()
    limits._packed_put("key", band)
    again = limits._packed_take("key")
    assert again == band and repr(again) == repr(band)
    limits.forget()
    assert limits._packed_take("key") is None, "forget() left a band behind"


def test_a_band_holding_anything_but_numbers_and_empty_cells_is_not_packed():
    limits.forget()
    limits._packed_put("int", _band(low=(1, 2, 3)))
    limits._packed_put("nan", _band(low=(1.0, float("nan"), 3.0)))
    limits._packed_put("none", None)
    assert not limits._PACKED


def test_the_packed_bands_stay_inside_their_bytes(monkeypatch):
    limits.forget()
    one = 6 * 3 * 8
    monkeypatch.setattr(limits, "_PACKED_MOST_BYTES", 2 * one)
    for key in "abc":
        limits._packed_put(key, _band())
    assert list(limits._PACKED) == ["b", "c"], "the oldest gives way"
    limits.forget()
