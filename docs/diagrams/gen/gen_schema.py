"""Extract tables, columns, PK, FK, UNIQUE, CHECK counts and indexes from BE/database/AI-VHRS_database_full.sql (pg_dump style).
Writes docs/diagrams/schema.json and schema.dbml."""
import re, sys, json, pathlib
sql = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")
out = pathlib.Path(sys.argv[2])
tables = {}
for m in re.finditer(r"CREATE TABLE public\.(\w+) \((.*?)\n\);", sql, re.S):
    name, body = m.group(1), m.group(2)
    cols, checks = [], []
    for line in body.split("\n"):
        line = line.strip().rstrip(",")
        if not line or line.startswith("--"): continue
        if line.upper().startswith(("CONSTRAINT","PRIMARY","UNIQUE","CHECK","FOREIGN")):
            mc = re.match(r"CONSTRAINT (\w+) CHECK \((.*)\)$", line)
            if mc: checks.append({"name": mc.group(1), "expr": mc.group(2)})
            continue
        mm = re.match(r'("?\w+"?)\s+(.+)', line)
        if mm:
            c = mm.group(1).strip('"'); rest = mm.group(2)
            typ = re.split(r"\s+(NOT NULL|DEFAULT|CHECK|REFERENCES|GENERATED)", rest)[0]
            cols.append({"name": c, "type": typ.strip(), "notnull": "NOT NULL" in rest, "default": bool(re.search("DEFAULT", rest))})
            if "CHECK" in rest.upper(): checks.append({"name": c, "expr": rest})
    tables[name] = {"columns": cols, "pk": [], "fk": [], "unique": [], "indexes": [], "checks": checks}
for m in re.finditer(r"ALTER TABLE ONLY public\.(\w+)\s+ADD CONSTRAINT (\w+) (PRIMARY KEY|UNIQUE|FOREIGN KEY) \((.*?)\)( REFERENCES public\.(\w+)\((.*?)\))?", sql, re.S):
    t, cn, kind, cols, _, rt, rc = m.groups()
    if t not in tables: continue
    cols = [c.strip().strip('"') for c in cols.split(",")]
    if kind == "PRIMARY KEY": tables[t]["pk"] = cols
    elif kind == "UNIQUE": tables[t]["unique"].append(cols)
    else: tables[t]["fk"].append({"cols": cols, "ref": rt, "refcols": [c.strip() for c in rc.split(",")]})
for m in re.finditer(r"CREATE (UNIQUE )?INDEX (\w+) ON public\.(\w+) USING (\w+) \((.*?)\)( WHERE .*?)?;", sql):
    u, iname, t, using, cols, where = m.groups()
    if t in tables: tables[t]["indexes"].append({"name": iname, "unique": bool(u), "using": using, "cols": cols, "partial": bool(where)})
trig = re.findall(r"CREATE TRIGGER (\w+) .*? ON public\.(\w+)", sql)
enums = re.findall(r"CREATE TYPE public\.(\w+) AS ENUM", sql)
json.dump({"tables": tables, "triggers": trig, "enums": enums}, open(out / "schema.json", "w"), indent=1, ensure_ascii=False)
# DBML
L = []
for t, d in sorted(tables.items()):
    L.append(f"Table {t} {{")
    for c in d["columns"]:
        a = []
        if c["name"] in d["pk"]: a.append("pk")
        if c["notnull"]: a.append("not null")
        L.append(f"  {c['name']} {re.sub(r'[^A-Za-z0-9_]', '_', c['type'].split('(')[0]) or 'text'}" + (f" [{', '.join(a)}]" if a else ""))
    L.append("}")
for t, d in sorted(tables.items()):
    for f in d["fk"]:
        if len(f["cols"]) == 1: L.append(f"Ref: {t}.{f['cols'][0]} > {f['ref']}.{f['refcols'][0]}")
(out / "schema.dbml").write_text("\n".join(L), encoding="utf-8")
print(len(tables), "tables;", sum(len(d['fk']) for d in tables.values()), "FK;", sum(len(d['indexes']) for d in tables.values()), "indexes;", len(trig), "triggers;", len(enums), "enums")
