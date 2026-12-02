"""Store editable category membership in a local JSON file."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
from threading import RLock


DEFAULT_FILE = Path(__file__).with_name("categories.default.json")
USER_FILE = Path(__file__).with_name("categories.json")
_lock = RLock()
_SLUG = re.compile(r"[a-z][a-z0-9_]{1,39}\Z")


class CategoryError(ValueError):
    pass


def _validate(categories: object) -> dict[str, list[str]]:
    if not isinstance(categories, dict) or len(categories) > 30:
        raise CategoryError("Category data must be an object with at most 30 categories")
    cleaned = {}
    for name, items in categories.items():
        if not isinstance(name, str) or not _SLUG.fullmatch(name):
            raise CategoryError("Category names must be lowercase words joined by underscores")
        if not isinstance(items, list) or len(items) > 300:
            raise CategoryError(f"{name} must contain no more than 300 items")
        if not all(isinstance(item, str) and 0 < len(item.strip()) <= 100 for item in items):
            raise CategoryError(f"{name} has an invalid item name")
        names = [item.strip() for item in items]
        if len({item.casefold() for item in names}) != len(names):
            raise CategoryError(f"{name} has duplicate items")
        cleaned[name] = sorted(names, key=str.casefold)
    return dict(sorted(cleaned.items()))


def load_categories(*, defaults: bool = False) -> dict[str, list[str]]:
    with _lock:
        path = DEFAULT_FILE if defaults or not USER_FILE.exists() else USER_FILE
        try:
            return _validate(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError) as exc:
            raise CategoryError(f"Could not read categories from {path.name}: {exc}") from exc


def _save(categories: dict[str, list[str]]) -> dict[str, list[str]]:
    cleaned = _validate(categories)
    tmp = USER_FILE.with_name(USER_FILE.name + ".tmp")
    try:
        # Write a complete file before swapping it in; readers should not see half a save.
        tmp.write_text(json.dumps(cleaned, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, USER_FILE)
    except OSError as exc:
        raise CategoryError(f"Could not save categories: {exc}") from exc
    return cleaned


def create_category(name: str) -> dict[str, list[str]]:
    if not isinstance(name, str) or not _SLUG.fullmatch(name):
        raise CategoryError("Use a lowercase name such as office_supplies")
    with _lock:
        categories = load_categories()
        if name in categories:
            raise CategoryError(f"Category {name} already exists")
        categories[name] = []
        return _save(categories)


def delete_category(name: str) -> dict[str, list[str]]:
    with _lock:
        categories = load_categories()
        if name not in categories:
            raise CategoryError(f"Category {name} does not exist")
        del categories[name]
        return _save(categories)


def change_item(name: str, item: str, *, remove: bool = False) -> dict[str, list[str]]:
    if not isinstance(item, str) or not 0 < len(item.strip()) <= 100:
        raise CategoryError("Enter an item name of at most 100 characters")
    item = item.strip()
    with _lock:
        categories = load_categories()
        if name not in categories:
            raise CategoryError(f"Category {name} does not exist")
        current = categories[name]
        existing = next((old for old in current if old.casefold() == item.casefold()), None)
        if remove:
            if existing is None:
                raise CategoryError(f"{item} is not in {name}")
            current.remove(existing)
        else:
            if existing is not None:
                raise CategoryError(f"{item} is already in {name}")
            current.append(item)
        return _save(categories)
