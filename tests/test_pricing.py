import random

import pytest

from bot.services.pricing import (
    allocate_unique_kopecks,
    calculate_print_price_kopecks,
    format_rub,
    format_rub_copyable,
)


def test_calculate_print_price_per_page_same_for_duplex() -> None:
    # 7 RUB/page = 700 kopecks
    assert calculate_print_price_kopecks(10, 1, 700, duplex=False) == 7000
    assert calculate_print_price_kopecks(10, 1, 700, duplex=True) == 7000
    assert calculate_print_price_kopecks(12, 2, 700, duplex=True) == 16800


def test_calculate_print_price_invalid_args() -> None:
    with pytest.raises(ValueError):
        calculate_print_price_kopecks(0, 1, 700)
    with pytest.raises(ValueError):
        calculate_print_price_kopecks(5, 0, 700)


def test_allocate_unique_kopecks_avoids_collisions() -> None:
    base = 8400
    active = {8400 + k for k in range(1, 99)}  # only 99 is free
    allocated = allocate_unique_kopecks(base, active, rng=random.Random(42))
    assert allocated == 99
    assert (base + allocated) not in active


def test_format_rub() -> None:
    assert format_rub(8400) == "84 ₽"
    assert format_rub(8437) == "84,37 ₽"
    assert format_rub(5) == "0,05 ₽"
    assert format_rub_copyable(8437) == "84.37"
