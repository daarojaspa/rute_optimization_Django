"""Trip parameters: the derived values follow the box and vehicle constants (constitution II)."""

import pytest

from routing import params


def test_max_detour_is_half_the_box_width() -> None:
    box_width = params.BOX_SPACING_MI * params.BOX_LENGTH_FACTOR * params.BOX_WIDTH_FACTOR

    assert params.MAX_DETOUR_MI == pytest.approx(box_width / 2)
    assert params.MAX_DETOUR_MI == pytest.approx(6.875)


def test_reserve_is_2_0625_gallons_with_default_parameters() -> None:
    assert params.RESERVE_GAL == pytest.approx(2.0625)


def test_usable_range_is_469_375_with_default_parameters() -> None:
    assert params.USABLE_RANGE_MI == pytest.approx(469.375)


def test_derived_values_have_no_binary_float_noise() -> None:
    # A station exactly at the usable range must compare equal to it (constitution II, `<=`).
    assert params.USABLE_RANGE_MI == 469.375
    assert params.MAX_DETOUR_MI == 6.875


def test_changing_box_width_factor_changes_reserve_and_range() -> None:
    wider = params.derive(box_width_factor=0.5)

    assert wider.max_detour_mi == pytest.approx(13.75)
    assert wider.reserve_gal > params.RESERVE_GAL
    assert wider.usable_range_mi < params.USABLE_RANGE_MI
