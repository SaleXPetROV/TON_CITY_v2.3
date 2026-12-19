"""Read-only, offline audit. Run python -m tools.econ.compare_sheet FILE.xlsx."""
import argparse
import csv
from collections import Counter
from datetime import datetime
import math
from pathlib import Path
import sys
import openpyxl

from .gramcity.config import BOOK, PRICE, PLOT_PRICE, CITY, COUNTS, TAX

STARTS = (5, *range(31, 256, 28))
# Exact ordered business names and corresponding products for this source version.
LABELS = [
    ('helios', '☀️ Helios', '⚡ Энергия'),
    ('scrap_yard', '🏗️ Scrap Yard', '🔩 Металл'),
    ('quartz_mine', '💎 Quartz Mine', '💠 Кварц'),
    ('nano_dc', '🖥️ Nano DC', '🔢 Вычисления'),
    ('signal_tower', '📡 Signal Tower', '📶 Трафик'),
    ('hydro_cooling', '❄️ Cold Storage', '🧊 Холод'),
    ('bio_farm', '🌿 Bio Farm', '🍏 Биомасса'),
    ('chips_factory', '🏭 Chip Factory', '💾 Чип'),
    ('ai_lab', '🧪 AI Lab', '🧠 ИИ-Модель'),
    ('nft_studio', '🎨 NFT Studio', '🖼️ NFT-Арт'),
    ('vr_club', '👓 VR Club', '🎬 VR-Контент'),
    ('logistics_hub', '🚁 Logistics', '⛽ Топливо'),
    ('cyber_cafe', '☕ Cyber Cafe', '🍱 Кибер-фуд'),
    ('repair_shop', '🛠️ Repair Zone', '🧰 Ремкомплект'),
    ('validator', '🛡️ Validator', '🔮 Neuro Core'),
    ('gram_bank', '🏦 Gram Bank', '📜 Gold Bill'),
    ('dex', '💹 DEX', '🎫 License'),
    ('casino', '🎰 Casino', '🎲 Luck Chip'),
    ('arena', '🏟️ Arena', '⚔️ War Protocol'),
    ('incubator', '🐣 Incubator', '🧬 Bio Module'),
    ('bridge', '🌉 Bridge', '🔑 Gateway Code'),
]


def compare(path):
    workbook = openpyxl.load_workbook(path, data_only=True, keep_links=False)
    sheet = workbook["Производство и потребление"]
    issues = []
    def check(cell, expected, kind):
        actual = sheet[cell].value
        if cell.startswith("G") and actual is None and expected == 0:
            return  # the one-input T1 rows have an empty second quantity
        if cell.startswith("AA") and actual is None and int(cell[2:]) >= 171:
            return  # AA is not present in the level 7–10 templates
        if actual == expected or (type(actual) in (float,int) and type(expected) in (float,int)
                                  and math.isclose(actual, expected, abs_tol=0.00001)):
            return
        issues.append((cell, kind, actual, expected))

    labels = {BOOK[name, 1].output: product for name, _, product in LABELS}
    for level, start in enumerate(STARTS, 1):
        need = Counter()
        for row in range(start, start+21):
            for key, amount in (("D","E"), ("F","G")):
                if sheet[amount+str(row)].value:
                    need[sheet[key+str(row)].value] += sheet[amount+str(row)].value * sheet["J"+str(row)].value
        prices = {sheet[f"B{r}"].value: sheet[f"R{r}"].value for r in range(start, start+21)}
        for offset, (name, label, product) in enumerate(LABELS):
            i = start + offset
            recipe = BOOK[name, level]
            def get(col):
                return sheet[col+str(i)].value
            if (get("A"), get("B")) != (label, product):
                raise ValueError(f"Unexpected business or output at A{i}:B{i}. Check workbook version.")
            expected = {"C": recipe.units, "D": labels[recipe.inputs[0][0]], "E": recipe.inputs[0][1],
                        "F": labels[recipe.inputs[1][0]] if len(recipe.inputs)>1 else "—",
                        "G": recipe.inputs[1][1] if len(recipe.inputs)>1 else 0,
                        "R": PRICE[recipe.output]/CITY, "AL":recipe.capacity, "J":COUNTS[name]}
            if level > 1:
                expected.update(AE=labels[recipe.step_material], AF=recipe.step_units, AG=recipe.step_cash/CITY)
            else:
                check(f"C{279+offset}", PLOT_PRICE[name]/CITY, "map_price")
            for col, value in expected.items():
                check(col+str(i), value, "map_count" if col=="J" else "game")
            gross = get("Q")*get("R")
            tax = gross*TAX[recipe.output]/10000
            inputs = sum(get(q)*prices[get(r)] for r,q in (("D","E"),("F","G")) if get(q))
            issued = get("J") * get("C")
            for col, value in {"Q":get("C"), "S":gross, "T":tax, "U":gross-tax, "V":inputs,
                               "W":gross-tax-inputs, "K":issued, "L":need[product], "M":issued-need[product],
                               "N":need[product]/issued if issued else None, "Z":tax*get("J"),
                               "AA":(gross-tax-inputs)*get("J")}.items():
                check(col+str(i), value, "sheet")
            if level > 1:
                check(f"AD{i}", get("W")*30, "sheet")
                check(f"AH{i}", get("AG")*get("J"), "sheet")
    for cell in sheet["AO"]:
        if isinstance(cell.value,datetime):
            issues.append((cell.coordinate,"date_in_rate",cell.value.date().isoformat(),"numeric rate required"))
    workbook.close()
    return issues


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("workbook",type=Path)
    args = cli.parse_args()
    rows = compare(args.workbook)
    output = csv.writer(sys.stdout, lineterminator="\n")
    output.writerow(["cell","check","sheet","expected"])
    output.writerows(rows)
