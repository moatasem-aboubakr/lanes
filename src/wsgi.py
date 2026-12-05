"""WSGI entry point.

Development:  flask --app wsgi run --debug        (from the src/ folder)
Production:   gunicorn --config ../deployment/gunicorn.conf.py wsgi:app
"""
from dotenv import load_dotenv

from app import create_app

load_dotenv()
app = create_app()

if __name__ == "__main__":
    app.run(debug=True, port=5000)
