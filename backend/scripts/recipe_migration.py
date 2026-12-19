"""M12. Run offline on an exported JSON array of business_config_overrides.
The input is never overwritten. Review the proposed copy before importing it."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import business_config as bc

OLD = {"repair_shop": "chips", "arena": "vr_experience"}


def convert(records):
    if not isinstance(records, list):
        raise ValueError("JSON array required")
    changed = []
    output = deepcopy(records)
    seen = set()
    for doc in output:
        key = doc["business_type"]
        key = bc.BUSINESS_KEY_MAP.get(key, key)
        if key in seen or key not in bc.BUSINESS_LEVELS:
            raise ValueError(f"duplicate or unknown type: {key}")
        seen.add(key)
        for level, inputs in (doc.get("consumption") or {}).items():
            recipe = bc.get_consumption_breakdown(key, bc._positive_units(level))
            old = OLD.get(key)
            if old and old in inputs:
                if "profit_ton" in inputs or inputs[old] != recipe["profit_ton"]:
                    raise ValueError(f"manually review {key} L{level}")
                inputs["profit_ton"] = inputs.pop(old)
                changed.append((key, level))
            if int(level) > 10 or not inputs or set(inputs) - recipe.keys():
                raise ValueError(f"unknown inputs: {key} L{level}")
            for qty in inputs.values():
                bc._positive_units(qty)
    return output, changed


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--out", type=Path)
    args = cli.parse_args()
    proposed, diff = convert(json.loads(args.source.read_text(encoding="utf-8")))
    print(json.dumps({"changed":diff,"count":len(diff)}))
    if args.out:
        with args.out.open("x", encoding="utf-8") as file:
            json.dump(proposed, file, ensure_ascii=False, indent=2)
            file.write("\n")
