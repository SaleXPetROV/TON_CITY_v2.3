"""Generate offline views from the economy register. Python 3.9+, no dependencies."""
import argparse
import ast
import html
import json
from collections import Counter
from pathlib import Path
from functools import lru_cache

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/economy_rework"
LEVELS = ["Not started", "In progress", "Code complete", "Tested", "Released", "Monitored"]
LABELS = ["Не начато", "В работе", "Код готов", "Проверено", "Выпущено", "Под наблюдением"]
IDS = [f"{letter}{i}" for letter, n in zip("CHML", (11,15,19,8)) for i in range(1,n+1)]


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Повтор ключа {key}")
        result[key] = value
    return result


@lru_cache(None)
def symbols(path):
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    return {getattr(n, "name", None) for n in ast.walk(tree)} | {
        n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}


def validate(items, packages):
    if set(items) != set(IDS) or len(packages) != 10:
        raise ValueError("Ожидаются 53 уникальных ID и 10 пакетов")
    for key, item in items.items():
        rank = LEVELS.index(item["status"])
        if item["wp"] not in range(1,11) or not item["code"]:
            raise ValueError(key)
        for field in ["title","cause","target","accept","impact"] + ["changes","risk","evidence","release","monitor"][:rank]:
            if not item[field].strip():
                raise ValueError(f"{key} — нет {field}")
        for ref in item["code"]:
            path, name = ref.split("#")
            if name not in symbols(path):
                raise ValueError(f"{key} — проверьте {ref}")
    for i, (name,status,criteria,next_step) in enumerate(packages,1):
        if status not in ("Ожидает","В работе","Проверено") or not all([name,criteria,next_step]):
            raise ValueError(f"WP{i}")
        if status == "Проверено" and any(v["wp"] == i and LEVELS.index(v["status"]) < 3 for v in items.values()):
            raise ValueError(f"WP{i} — есть непроверенные задачи")


def render(items, packages):
    counts = Counter(v["status"] for v in items.values())
    summary = " · ".join(f"{label} {counts[level]}" for level,label in zip(LEVELS,LABELS))
    plan = ["# GRAM CITY · Контроль исполнения", "", summary, "",
            "Единица учёта — один ID из ТЗ. Пакеты описывают область ответственности. Для WP8 и WP10 критерии сквозные, собственных ID нет. WP9 охватывает интеграцию всех пакетов и отдельно L1.",
            "", "Порядок обновления и условия выпуска изложены в [MASTER_PLAN.md](MASTER_PLAN.md). Подробности доступны в [автономной панели](CONTROL.html).",""]
    esc = html.escape
    cards = []
    rows = []
    for wp,(name,status,gate,step) in enumerate(packages,1):
        keys = [k for k in IDS if items[k]["wp"] == wp]
        plan.extend([f"## WP{wp} · {name} — {status}", "", f"**Приёмка.** {gate}", "", f"**Следующий шаг.** {step}", ""])
        cards.append(f'<button data-wp="{wp}" aria-pressed="false"><small>WP{wp} · {len(keys) if keys else "Все"} ID</small><b>{esc(name)}</b><span>{esc(status)}</span></button>')
        if not keys:
            continue
        plan.extend(["|ID|Проблема|Этап|Проверка|","|---|---|---|---|"])
        for key in keys:
            r = items[key]
            rank = LEVELS.index(r["status"])
            label = LABELS[rank]
            title = r["title"].replace("|","/")
            proof = r["evidence"] or "Нет результата"
            plan.append(f'|[{key}](#{key.lower()})|{title}|{r["status"]}|{proof}|')
            body = ""
            for field,head in (("changes","Сделано"),("evidence","Проверки"),("risk","Что осталось"),("code","Точки проверки"),("accept","Приёмка по ТЗ"),("cause","Причина по ТЗ"),("target","Предложение ТЗ"),("impact","Эффект по ТЗ"),("release","Выпуск"),("monitor","Наблюдение")):
                val = r[field]
                if not val:
                    continue
                val = " · ".join(val) if isinstance(val,list) else val
                body += f"<h3>{head}</h3><p>{esc(val)}</p>"
            rows.append(f'<details data-wp="{wp}" data-level="{rank}" data-priority="{key[0]}"><summary><strong>{key}</strong><small>WP{wp}</small><b>{esc(title)}</b><span class="s{rank}">{label}</span></summary><section>{body}</section></details>')
        plan.append("")
    plan += ["## Карточки", "", "Причина, целевая логика и эффект приведены по ТЗ. Подтверждённые результаты указаны отдельно. Пути относятся к корню проекта.", ""]
    for key in IDS:
        r = items[key]
        plan += [f"### {key}", "", f"**WP{r['wp']} · {r['status']}** — {r['title']}", "", " · ".join(f"`{x}`" for x in r["code"]), ""]
        for field,head in (("cause","Гипотеза аудита"),("target","Цель ТЗ"),("accept","Приёмка"),("impact","Игроки и экономика"),("changes","Фактически"),("evidence","Результат"),("risk","Ограничения"),("release","Выпуск"),("monitor","Наблюдение")):
            if r[field] or field in ("changes","evidence","risk"):
                fallback = {"changes":"Нет правок.","evidence":"Сценарий не проверен.","risk":"Гипотеза требует проверки на актуальных данных."}
                plan.extend([f"**{head}.** {r[field] or fallback.get(field)}", ""])
    template = (DOC/"template.html").read_text(encoding="utf-8")
    page = template.replace("@CARDS@", "".join(cards)).replace("@ROWS@", "".join(rows))
    page = page.replace("@STATES@", "".join(f'<option value="{i}">{label} ({counts[LEVELS[i]]})</option>' for i,label in enumerate(LABELS)))
    page = page.replace("@TOTALS@", "".join(f'<div><strong>{counts[LEVELS[i]]}</strong>{label}</div>' for i,label in enumerate(LABELS)))
    page = page.replace("@GATES@", json.dumps(packages, ensure_ascii=False).replace("<","\\u003c"))
    return {"AUDIT_TRACKER.md":"\n".join(plan), "CONTROL.html":page}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Проверить без записи")
    args = parser.parse_args()
    items, packages = [json.loads((DOC/name).read_text(encoding="utf-8"), object_pairs_hook=unique)
                       for name in ("issues.json","packages.json")]
    validate(items, packages)
    for name,data in render(items, packages).items():
        if args.check:
            if (DOC/name).read_text(encoding="utf-8") != data:
                raise SystemExit(f"Устарел {name}")
        else:
            (DOC/name).write_text(data, encoding="utf-8")
    print("53 ID · 10 WP", dict(Counter(r["status"] for r in items.values())))
