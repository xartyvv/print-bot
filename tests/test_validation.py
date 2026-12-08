import pytest

from bot.db.models import Gender
from bot.services.validation import (
    detect_gender_from_full_name,
    validate_full_name,
    validate_group,
    validate_room,
)


@pytest.mark.parametrize(
    ("raw", "expected_ok", "expected_val"),
    [
        ("иванов иван иванович", True, "Иванов Иван Иванович"),
        ("  Петрова   Анна-Мария   Сергеевна ", True, "Петрова Анна-Мария Сергеевна"),
        ("Иванов Иван", True, "Иванов Иван"),
        ("Иван", False, ""),
        ("Иванов 123", False, ""),
        ("", False, ""),
    ],
)
def test_validate_full_name(raw: str, expected_ok: bool, expected_val: str) -> None:
    ok, val = validate_full_name(raw)
    assert ok is expected_ok
    if expected_ok:
        assert val == expected_val


@pytest.mark.parametrize(
    ("raw", "expected_ok"),
    [
        ("4376", True),
        ("0001", True),
        ("437", False),
        ("43765", False),
        ("43a6", False),
    ],
)
def test_validate_group(raw: str, expected_ok: bool) -> None:
    ok, _ = validate_group(raw)
    assert ok is expected_ok


@pytest.mark.parametrize(
    ("raw", "expected_ok"),
    [
        ("412", True),
        ("412а", True),
        ("412/2", True),
        ("", False),
        ("a" * 25, False),
    ],
)
def test_validate_room(raw: str, expected_ok: bool) -> None:
    ok, _ = validate_room(raw)
    assert ok is expected_ok


@pytest.mark.parametrize(
    ("full_name", "expected"),
    [
        ("Иванов Иван Иванович", Gender.MALE),
        ("Смирнов Алексей Ильич", Gender.MALE),
        ("Петрова Мария Сергеевна", Gender.FEMALE),
        ("Кузнецова Ольга Никитична", Gender.FEMALE),
        ("Иванов Иван", None),
        ("Ли Вэй", None),
    ],
)
def test_detect_gender_from_full_name(full_name: str, expected: Gender | None) -> None:
    assert detect_gender_from_full_name(full_name) is expected
