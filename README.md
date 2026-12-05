# Wayne's Health & Fitness — static site

A fully static, mobile-friendly page (HTML + CSS, inline SVG charts, no server code, no external requests).
All links are relative, so the contents of `site/` can be uploaded to any folder on a web host.

## Deploy
Upload the **contents of `site/`** (`index.html`, `style.css`, `data.json`) to the target folder.
The page is regenerated daily; pull the latest `main` and re-upload `site/`.

## Regenerate
```
python3 generate.py            # reads the log folder, writes site/
./update.sh                    # regenerate, then commit + push only if site/ changed
```
Log folder defaults to the path inside `generate.py`; override with `--logs DIR` or `HEALTH_LOGS_DIR`.
Python 3.9+ standard library only.

## Inputs
`gym-sessions.md`, `body-comp.md`, `supplies.md`. Only numbers are published; free-text notes are never copied.
The generator refuses to write output if a blocked word appears in it.

`docs/` is an identical mirror of `site/` (GitHub Pages can only serve `/` or `/docs`). Preview: https://waynestuckart.github.io/health-site/
