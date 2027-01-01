# XBRL Agent v2

Turns audited financial statement PDFs into a filled XBRL workbook for review. Python, FastAPI, React.

## Run

Python 3.12 and Node.js (20.19, 22.12, 24 or later). Copy `.env.example` to `.env`, add your API key, then run `./start.sh` (macOS/Linux) or `start.bat` (Windows). Opens at http://localhost:8100.

## Tests

```bash
venv/bin/python -m pytest tests/ -q
cd web && npm test
```

Work in progress.
