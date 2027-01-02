"""`uvicorn main:app` — the start command of servers set up before run_site.py: it must keep working, so `app` stays here.
`python main.py` starts the API for local development. The application itself is server.py."""
from server import app  # noqa: F401

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=8001, reload=True)
