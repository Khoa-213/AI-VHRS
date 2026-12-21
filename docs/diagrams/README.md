# Diagram sources of Report 4 (Software Design Document)

Each diagram is drawn by a Python script (matplotlib, kit `dg.py`; sequence diagrams use `seqkit.py`) and saved as a PNG next to it.
Run `python3 NN-name.py` in this folder to redraw. Text mirrors (`.puml`, `.mmd`) are written by the scripts.

| File | Content |
|---|---|
| 01-component.py | Component diagram (also 01-component.puml) |
| 02-deployment.py | Deployment diagram |
| 03-erd-conceptual.py | Conceptual ERD |
| 04-erd-logical.py | Logical ERD, 8 figures (data: schema.json) |
| 05-class.py | Class diagram of the core business domain |
| 06-sequence.py | Four sequence diagrams |
| 07-flowchart.py | Flowchart of Algorithm 1 (OT-1 stroke recovery) |

Generated from the code (scripts in `gen/`, run on 07/12/2026): `api_endpoints.csv` (gen_api.py), `schema.json` and `schema.dbml`
(gen_schema.py, from BE/database/AI-VHRS_database_full.sql; re-run on 08/12/2026 to list the check constraints), `structure.txt` and
`structure.json` (gen_structure.py).
