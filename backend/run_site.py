"""The site in several processes, with the players spread evenly between them.

    python run_site.py --port 8001               as many processes as the computer can carry
    python run_site.py --port 8001 --workers 3   exactly three (or WORKERS=3 in the environment)

`uvicorn --workers N` gives all processes one common socket: whoever wakes up first takes a whole bunch of players
and is late with the answers while the others have nothing to do. Here every process has a socket of its own on the
same port and the system shares the connections out. A process that died is started again; the others keep answering.
"""
import argparse
import os
import signal
import socket
import subprocess
import sys
import time

MB_PER_WORKER = 900                     # ~300 MB each, plus the jobs process, the database and some air


def how_many(asked: str) -> int:
    if asked.strip().isdigit() and int(asked) > 0:
        return int(asked)
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 2 ** 20
    return max(1, min(4, os.cpu_count() or 1, memory // MB_PER_WORKER))


def _socket(host: str, port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    sock.bind((host, port))
    sock.set_inheritable(True)
    return sock


def worker(args) -> None:
    import uvicorn
    # Requests come through nginx on the same computer or from the docker network; who the player is, is decided by
    # ip_watch.py — uvicorn's own rule (X-Forwarded-For only from 127.0.0.1) stays as it was.
    config = uvicorn.Config("server:app", log_level=args.log_level, timeout_graceful_shutdown=20,
                            timeout_keep_alive=75)          # longer than nginx holds its own (60 s)
    uvicorn.Server(config).run(sockets=[_socket(args.host, args.port)])


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8001)
    p.add_argument("--workers", default=os.environ.get("WORKERS", "auto"))
    p.add_argument("--log-level", default="info")
    p.add_argument("--one", action="store_true", help=argparse.SUPPRESS)
    args = p.parse_args()
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    n = how_many(args.workers)
    if args.one or n == 1:
        return worker(args)

    command = [sys.executable, os.path.abspath(__file__), "--one", "--host", args.host, "--port", str(args.port),
               "--log-level", args.log_level]
    children, started, stopping = {}, {}, []

    def start(k: int) -> None:
        children[k], started[k] = subprocess.Popen(command), time.monotonic()

    def stop(*_) -> None:
        stopping.append(1)
        for child in children.values():
            child.terminate()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print(f"{n} processes of the site on port {args.port}", flush=True)
    for k in range(n):
        start(k)
    while not stopping:
        time.sleep(1)
        for k, child in list(children.items()):
            if child.poll() is not None and not stopping:
                print(f"process {child.pid} ended with code {child.returncode}: starting it again", flush=True)
                if time.monotonic() - started[k] < 30:
                    time.sleep(3)                       # it dies at once: not in a mad circle
                if not stopping:
                    start(k)
    for child in children.values():
        child.wait()


if __name__ == "__main__":
    main()
