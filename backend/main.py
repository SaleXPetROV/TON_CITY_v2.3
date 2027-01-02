"""`python main.py` starts the API for local development. The application itself is server.py."""
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=8001, reload=True)
