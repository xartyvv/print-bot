from __future__ import annotations

import re

from bot.db.models import Gender

_NAME_RE = re.compile(r"^[А-ЯЁа-яёA-Za-z-]+(?:\s+[А-ЯЁа-яёA-Za-z-]+){1,3}$")
_GROUP_RE = re.compile(r"^\d{4}$")
_ROOM_RE = re.compile(r"^[А-ЯЁа-яёA-Za-z0-9/\-\s]{1,20}$")

_MALE_PATRONYMIC_SUFFIXES = ("ович", "евич", "ьич", "ич")
_FEMALE_PATRONYMIC_SUFFIXES = ("овна", "евна", "ична", "инична", "чна", "на")


def normalize_spaces(text: str) -> str:
    return " ".join(text.strip().split())


def validate_full_name(raw: str) -> tuple[bool, str]:
    cleaned = normalize_spaces(raw)
    if len(cleaned) < 4 or len(cleaned) > 150:
        return False, "Введите ФИО полностью (от 4 до 150 символов), например: Иванов Иван Иванович."
    if not _NAME_RE.match(cleaned):
        return (
            False,
            "ФИО должно содержать минимум фамилию и имя (только буквы и дефис), без цифр.",
        )
    parts = cleaned.split()
    normalized = " ".join(p[:1].upper() + p[1:].lower() if "-" not in p else "-".join(s[:1].upper() + s[1:].lower() for s in p.split("-")) for p in parts)
    return True, normalized


def validate_group(raw: str) -> tuple[bool, str]:
    cleaned = raw.strip()
    if not _GROUP_RE.match(cleaned):
        return False, "Номер группы должен состоять ровно из 4 цифр, например: 4376."
    return True, cleaned


def validate_room(raw: str) -> tuple[bool, str]:
    cleaned = normalize_spaces(raw)
    if not cleaned or not _ROOM_RE.match(cleaned):
        return False, "Введите корректный номер комнаты (до 20 символов), например: 412."
    return True, cleaned


def detect_gender_from_full_name(full_name: str) -> Gender | None:
    """Detect gender by Russian patronymic (3rd word). Returns None if uncertain."""
    parts = normalize_spaces(full_name).split()
    if len(parts) < 3:
        return None
    patronymic = parts[2].lower()
    if patronymic.endswith(_MALE_PATRONYMIC_SUFFIXES):
        return Gender.MALE
    if patronymic.endswith(_FEMALE_PATRONYMIC_SUFFIXES):
        return Gender.FEMALE
    return None
