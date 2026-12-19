"""Offline route inventory. Do not retain request parameters, IPs or headers."""
import argparse
import csv
import re
from collections import Counter
from pathlib import Path

from fastapi import routing
from starlette.routing import compile_path

_REQUEST = re.compile(r'"(GET|HEAD|POST|PUT|PATCH|DELETE|OPTIONS) ([^ ?"]+)(?:\?[^ "]+)? HTTP/[^"]+" (\d{3})')


def inventory(app):
    paths = app.openapi()["paths"]
    routes = routing.iter_route_contexts(app.routes) if hasattr(routing, "iter_route_contexts") else app.routes
    result = []
    for route in routes:
        path = getattr(route, "path", "")
        if not path:
            continue
        endpoint = getattr(route, "endpoint", None)
        symbol = getattr(endpoint, "__module__", "") + "." + getattr(endpoint, "__qualname__", "")
        for method in sorted(getattr(route, "methods", None) or ["WS"]):
            result.append({"method": method, "path": path, "handler": symbol,
                           "openapi": int(method.lower() in paths.get(route.path_format or path, {}))})
    return result


def count_requests(rows, logs):
    rules = [(row["method"], compile_path(row["path"])[0], i) for i, row in enumerate(rows)]
    totals = Counter()
    for path in logs:
        with path.open(encoding="utf-8", errors="replace") as data:
            for line in data:
                m = _REQUEST.search(line)
                if not m:
                    totals["unparsed"] += 1
                    continue
                method, url, status = m.groups()
                for route_method, pattern, index in rules:
                    if method == route_method and pattern.fullmatch(url):
                        totals[index, "all"] += 1
                        if status.startswith("2"):
                            totals[index, "2xx"] += 1
                        break
                else:
                    totals["unmatched"] += 1
    for i, row in enumerate(rows):
        for kind in ("all", "2xx"):
            row["hits_" + kind] = totals[i, kind] if logs else ""
    return {"unparsed": totals["unparsed"], "unmatched": totals["unmatched"]}


if __name__ == "__main__":
    from server import app
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--access-log", type=Path, action="append", default=[])
    args = parser.parse_args()
    rows = inventory(app)
    stats = count_requests(rows, args.access_log)
    with args.out.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print(len(rows), "method-path entries,", len(app.openapi()["paths"]), "OpenAPI paths,", stats)

