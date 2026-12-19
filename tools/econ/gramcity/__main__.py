"""Generate deterministic CSVs. No connection to game systems."""
import argparse
import csv
import hashlib
import json
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from pathlib import Path

from .config import ROOT, SEED, fingerprint, COUNTS, MAP, PRICE, G, TAX
from .study import complete_levels, experiments, simulate
from .diagnostics import capacity, cycles, materials, sensitivity


def save_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def run(out, seed, jobs):
    tasks = list(experiments(seed))
    records = defaultdict(list)
    pool = ProcessPoolExecutor(jobs) if jobs > 1 else None
    try:
        results = pool.map(simulate, tasks) if pool else map(simulate, tasks)
        for n, (group, data) in enumerate(results, 1):
            records["runs" if group in ("levels", "vr") else group].extend(data.pop("summary"))
            for k, rows in data.items():
                records[k].extend(rows)
            if n % 10 == 0:
                print(f"{n}/{len(tasks)}", flush=True)
    finally:
        if pool:
            pool.shutdown(cancel_futures=True)
    complete_levels(records["levels"])
    complete_levels(records["paired"])
    records["capacity"] = list(capacity())
    records["cycles"] = list(cycles())
    records["materials"] = list(materials(records["resources"]))
    sensitivity(records["sensitivity"])
    out.mkdir(exist_ok=True, parents=True)
    manifest = {
        "seed": seed, "inputs_sha256": fingerprint(), "map": MAP["version"], "counts": dict(COUNTS),
        "prices_gram": {r: v / G for r, v in PRICE.items()}, "tax_bp": TAX,
        "experiments": len(tasks), "island_days": sum(max(t.horizons) for t in tasks),
        "files": {},
    }
    scenarios = [dict(group=t.group, horizons="/".join(map(str, t.horizons)), **asdict(t.scenario)) for t in tasks]
    records["scenarios"] = scenarios
    for name in sorted(records):
        rows = records[name]
        path = out / (name + ".csv")
        save_csv(path, rows)
        manifest["files"][path.name] = {"rows": len(rows), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{len(tasks)} сценариев, {manifest['island_days']} игровых суток. {out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "docs/economy_rework/simulation")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    run(args.out, args.seed, args.jobs)
