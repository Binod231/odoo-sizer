# Contributing

```
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
pytest
```

Good first issues:

- A profile for another app (ERPNext, Django, WordPress, Nextcloud).
- Separate database server sizing.
- HTML or PDF report output.
- Authenticated user flows (login, then browse backend pages) behind an opt-in flag.
- Windows and macOS support for reading server stats (today the server under test must be Linux).

Share real results: open an issue with hardware, Odoo version, the `results.json` and what you actually needed.
The sizing model improves with real data.

Keep the sizing math in `sizing.py` pure (no network, no files) and add a test for each change to it.
