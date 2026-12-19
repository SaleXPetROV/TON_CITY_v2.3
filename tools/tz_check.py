#!/usr/bin/env python3
"""Матрица приёмки по ТЗ «53 проблемы экономического движка».

Запускает backend/tests/tz (тесты с меткой @pytest.mark.tz("ID")), сводит итог
по каждому из 53 пунктов и печатает таблицу: критерий закрытия из раздела 11 ТЗ,
статус из самоотчёта Codex (docs/economy_rework/issues.json), число тестов и итог.

    cd backend
    export GRAM_TEST_MONGO="mongodb://127.0.0.1:27981/?directConnection=true"
    python ../tools/tz_check.py                 # таблица в консоль
    python ../tools/tz_check.py --md ../docs/economy_rework/TZ_CHECK.md

Код выхода 1, если хотя бы один тест упал. Пункт без тестов помечается «нет проверки».
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
CRITERIA = json.loads((BACKEND / "tests/tz/criteria.json").read_text(encoding="utf-8"))
ISSUES = ROOT / "docs/economy_rework/issues.json"


def run_tests(extra):
    with tempfile.TemporaryDirectory() as tmp:
        xml = Path(tmp) / "tz.xml"
        cmd = [sys.executable, "-m", "pytest", "tests/tz", "-q", "-p", "no:cacheprovider",
               f"--junitxml={xml}", "-o", "junit_family=xunit1", *extra]
        env = os.environ.copy()
        if not env.get("GRAM_TEST_MONGO"):
            sys.exit("Задайте GRAM_TEST_MONGO — адрес локального replica set (раздел 8 ТЗ)")
        env.setdefault("MONGO_URL", env["GRAM_TEST_MONGO"])
        env.setdefault("DB_NAME", "test_gram_tz")
        proc = subprocess.run(cmd, cwd=BACKEND, env=env)
        if not xml.exists():
            sys.exit(f"pytest не создал отчёт (код {proc.returncode})")
        return ET.parse(xml).getroot()


def collect(root):
    by_issue = defaultdict(list)
    for case in root.iter("testcase"):
        outcome = "passed"
        for tag, name in (("failure", "failed"), ("error", "failed"), ("skipped", "skipped")):
            if case.find(tag) is not None:
                outcome = name
        name = f"{case.get('classname')}::{case.get('name')}"
        for prop in case.iter("property"):
            if prop.get("name") == "tz":
                by_issue[prop.get("value")].append((name, outcome))
    return by_issue


def verdict(results):
    if not results:
        return "нет проверки"
    outcomes = {o for _, o in results}
    if "failed" in outcomes:
        return "НЕ ПРОЙДЕНО"
    if outcomes == {"skipped"}:
        return "пропущено"
    return "пройдено"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--md", help="записать матрицу в Markdown-файл")
    ap.add_argument("pytest_args", nargs="*", help="дополнительные аргументы pytest")
    args = ap.parse_args()
    codex = json.loads(ISSUES.read_text(encoding="utf-8")) if ISSUES.exists() else {}
    by_issue = collect(run_tests(args.pytest_args))

    rows, failed = [], False
    for issue, crit in CRITERIA.items():
        res = by_issue.get(issue, [])
        v = verdict(res)
        failed |= v == "НЕ ПРОЙДЕНО"
        ok = sum(o == "passed" for _, o in res)
        rows.append((issue, crit["closure"], codex.get(issue, {}).get("status", "—"), f"{ok}/{len(res)}", v,
                     [n for n, o in res if o == "failed"]))

    lines = ["| ID | Критерий закрытия (ТЗ, раздел 11) | Статус Codex | Тесты | Итог |",
             "|---|---|---|---|---|"]
    for issue, closure, status, count, v, bad in rows:
        lines.append(f"| {issue} | {closure} | {status} | {count} | {v} |")
    fails = [(i, n) for i, *_, bad in rows for n in bad]
    if fails:
        lines += ["", "Упавшие тесты:"] + [f"- {i}: `{n}`" for i, n in fails]
    summary = defaultdict(int)
    for row in rows:
        summary[row[4]] += 1
    lines += ["", "Итого: " + ", ".join(f"{k} — {v}" for k, v in sorted(summary.items()))]
    text = "\n".join(lines)
    print(text)
    if args.md:
        Path(args.md).write_text("# Проверка приёмки по ТЗ (53 пункта)\n\n"
                                 "Файл создаёт `tools/tz_check.py`, вручную не править.\n\n" + text + "\n",
                                 encoding="utf-8")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
