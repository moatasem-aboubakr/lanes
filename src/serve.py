"""Run Lanes with Waitress, a production WSGI server that also works on Windows.

    python serve.py              -> http://localhost:5000
    python serve.py --port 8080

The Flask development server (``flask run``) handles one connection at a time and
re-sends static files on every click, which feels slow; Waitress is multi-threaded,
keeps connections alive and listens on IPv4 and IPv6, so ``localhost`` answers at once.
"""
import argparse

from dotenv import load_dotenv
from waitress import serve

import repositories
from app import create_app

load_dotenv()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Serve Lanes with Waitress")
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--threads", type=int, default=8)
    args = parser.parse_args()
    app = create_app()
    # Waitress is a single process, so creating the missing tables here cannot race with another server.
    with app.app_context():
        repositories.create_schema()
    print(f"Lanes is running on http://{args.host}:{args.port}  (Ctrl+C to stop)")
    serve(app, host=args.host, port=args.port, threads=args.threads, ident="Lanes")
