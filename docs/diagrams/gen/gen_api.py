"""Generate the endpoint list by AST-parsing BE/app/api/v1/*.py (no import of the app: FastAPI is not needed).
Output: docs/diagrams/api_endpoints.csv  (router_file, router_var, method, path, function, roles, summary)"""
import ast, sys, csv, pathlib, re
root = pathlib.Path(sys.argv[1]); out = pathlib.Path(sys.argv[2])
rows = []
for f in sorted((root / "app/api/v1").glob("*.py")):
    if f.name == "__init__.py": continue
    tree = ast.parse(f.read_text(encoding="utf-8"))
    deps = {}   # name -> roles in Annotated[..., Depends(require_roles(...))]
    for n in tree.body:
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name):
            src = ast.unparse(n.value)
            m = re.findall(r"RoleCode\.(\w+)", src)
            if "require_roles" in src or "Depends" in src: deps[n.targets[0].id] = m or ["AUTH"]
    prefixes = {}
    for n in tree.body:
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and getattr(n.value.func, "id", "") == "APIRouter":
            pre = ""
            for k in n.value.keywords:
                if k.arg == "prefix": pre = ast.literal_eval(k.value)
            prefixes[n.targets[0].id] = pre
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in fn.decorator_list:
                if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in ("get","post","put","patch","delete") and isinstance(d.func.value, ast.Name) and d.func.value.id in prefixes:
                    path = ast.literal_eval(d.args[0]) if d.args and isinstance(d.args[0], ast.Constant) else ""
                    roles = set()
                    for a in fn.args.args + fn.args.kwonlyargs:
                        if a.annotation is not None:
                            s = ast.unparse(a.annotation)
                            for name, r in deps.items():
                                if re.search(r"\b%s\b" % name, s): roles.update(r)
                            roles.update(re.findall(r"RoleCode\.(\w+)", s))
                    summ = next((k.value.value for k in d.keywords if k.arg == "summary" and isinstance(k.value, ast.Constant)), "")
                    rows.append([f.name, d.func.value.id, d.func.attr.upper(), "/api/v1" + prefixes[d.func.value.id] + path, fn.name, ",".join(sorted(roles)), summ])
out.parent.mkdir(parents=True, exist_ok=True)
with open(out, "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh); w.writerow(["file","router","method","path","function","roles","summary"]); w.writerows(rows)
print(len(rows), "endpoints")
