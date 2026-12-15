# Diagrams

The diagrams are drawn by `build_diagrams.py` with hand-set layouts, not by an auto-layout tool, so the lines stay readable. Each one is written as SVG and PNG in a light and a dark version (`-dark`).

| Diagram | Files |
| --- | --- |
| Architecture | `architecture` |
| Bronze, Silver, Gold | `medallion` |
| How it is built with AI agents | `ai-workflow` |
| Source tables | `source-erd` |
| Gold star (all columns) | `gold-star` |
| Gold star (key columns, for slides and posts) | `gold-star-brief` |

Regenerate from the repository root:

```sh
python3 docs/diagrams/build_diagrams.py
```

It needs Pillow (to measure text) and google-chrome (for the PNGs; they are skipped without it). The table columns are typed into the script and show the key columns only. Update them together with `backend/app/db/migrations.sql` and `backend/app/db/gold.py`.
