"""Проверки приёмки по ТЗ «53 проблемы экономического движка».

Каждый тест помечается ``@pytest.mark.tz("C5")`` (можно несколько ID).
``tools/tz_check.py`` собирает по этим меткам матрицу по всем 53 пунктам.
Тесты с настоящими транзакциями и гонками идут на одноразовой базе
локального replica set (раздел 8 ТЗ): ``GRAM_TEST_MONGO=mongodb://127.0.0.1:<port>/?directConnection=true``.
"""
import json
from pathlib import Path

import pytest

CRITERIA = json.loads((Path(__file__).parent / "criteria.json").read_text(encoding="utf-8"))


def pytest_configure(config):
    config.addinivalue_line("markers", "tz(*ids): пункт ТЗ (C1…L8), который проверяет тест")


def pytest_collection_modifyitems(config, items):
    for item in items:
        for mark in item.iter_markers("tz"):
            for issue in mark.args:
                assert issue in CRITERIA, f"{item.nodeid}: неизвестный пункт ТЗ {issue}"
                item.user_properties.append(("tz", issue))
