from __future__ import annotations

import random


def calculate_print_price_kopecks(
    pages: int,
    copies: int,
    price_per_page_kopecks: int,
    duplex: bool = False,
) -> int:
    """
    Calculate print price in kopecks.
    Per user specification: price is per printed page (7 RUB/page),
    same for single-sided and duplex.
    """
    _ = duplex
    if pages <= 0 or copies <= 0 or price_per_page_kopecks < 0:
        raise ValueError("pages and copies must be positive integers")
    return pages * copies * price_per_page_kopecks


def allocate_unique_kopecks(
    base_payable_kopecks: int,
    active_payable_amounts: set[int],
    rng: random.Random | None = None,
) -> int:
    """
    Allocate unique kopecks (1..99) so that base_payable_kopecks + unique_kopecks
    does not collide with any currently active SBP payment amount.
    """
    if base_payable_kopecks <= 0:
        return 0
    candidates = list(range(1, 100))
    generator = rng or random.SystemRandom()
    generator.shuffle(candidates)
    for kopecks in candidates:
        if (base_payable_kopecks + kopecks) not in active_payable_amounts:
            return kopecks
    # Fallback if all 99 slots for the exact ruble amount are taken simultaneously
    return candidates[0]


def format_rub(kopecks: int) -> str:
    sign = "-" if kopecks < 0 else ""
    abs_val = abs(kopecks)
    rub = abs_val // 100
    kop = abs_val % 100
    if kop == 0:
        return f"{sign}{rub} ₽"
    return f"{sign}{rub},{kop:02d} ₽"


def format_rub_copyable(kopecks: int) -> str:
    rub = kopecks // 100
    kop = kopecks % 100
    return f"{rub}.{kop:02d}"
