"""Writes the PlantUML mirror (.puml) of every figure from the data in the matching .py file.
Run: python3 make_puml.py   (the .puml files were not rendered in the authoring environment)"""
import importlib.util, re
def load(n):
    s = importlib.util.spec_from_file_location('m' + n[:2], n); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
H = "@startuml\n!include style.iuml\n"
def q(s): return s.replace('"', "'")
def activity(py, title):
    m = load(py); o = H + f"title {title}\n"
    for i, ln in enumerate(m.lanes): pass
    # PlantUML swimlanes are sequential; each node is emitted as a labelled action in its lane
    cur = None; order = sorted(m.N.items(), key=lambda kv: (kv[1][3], kv[1][2]))
    for k, (kind, lane, dx, row, text) in order:
        ln = m.lanes[lane]
        if ln != cur: o += f"|{ln}|\n"; cur = ln
        if kind == 'start': o += "start\n"
        elif kind == 'end': o += f"stop  ' {q(text)}\n" if not text else f"end  ' {q(text)}\n"
        elif kind == 'decision': o += f"if ({q(text)}) then (yes)\nendif  ' node {k}\n"
        else: o += f":{q(text)};  ' node {k}\n"
    o += "note right: transitions between nodes are listed in the .py file (edge list E)\n@enduml\n"
    return o
def usecase(py, title):
    m = load(py); o = H + f"left to right direction\ntitle {title}\n"
    for a, (side, y, st) in m.actors.items():
        o += f'actor "{a}" as {re.sub(r"[^A-Za-z]", "", a)}' + (f' <<{st}>>' if st else '') + "\n"
    o += 'rectangle "AI-VHRS" {\n'
    for k, v in m.ucs.items(): o += f'  usecase "{k}\\n{v[2]}" as {k.replace("-", "")}\n'
    o += "}\n"
    for a, u in m.assoc: o += f'{re.sub(r"[^A-Za-z]", "", a)} -- {u.replace("-", "")}\n'
    for a, b, t in getattr(m, "rels", []): o += f'{a.replace("-", "")} ..> {b.replace("-", "")} : <<{t}>>\n'
    return o + "@enduml\n"
def state(py, title):
    m = load(py); o = H + f"title {title}\n[*] --> {m.T[0][0]}\n"
    for e in m.E:
        b = '[*]' if e['b'] == '__END__' else e['b']
        l = (e.get('label') or '').replace('\n', ' ')
        o += f"{e['a']} --> {b}" + (f" : {q(l)}" if l else '') + "\n"
    if not any(e['b'] == '__END__' for e in m.E):
        for f in m.nodes:
            if f == 'FINISHED': o += f"{f} --> [*]\n"
    return o + "@enduml\n"
def screens(py, title, S, E, dialogs=()):
    o = H + f"title {title}\n"
    for k, v in S.items(): o += (f'state "{v}" as {k} <<dialog>>\n' if k in dialogs else f'state "{v}" as {k}\n')
    o += f"[*] --> {E[0][0]} : open application\n"
    for e in E: o += f"{e[0]} --> {e[1]} : {q(e[2])}\n"
    return o + "@enduml\n"
W = lambda n, t: open(n, 'w').write(t)
for n, t in [('05-usecase-customer', 'Figure 5'), ('06-usecase-workshop', 'Figure 6'), ('07-usecase-admin', 'Figure 7'), ('08-usecase-production', 'Figure 8')]:
    W(n + '.puml', usecase(n + '.py', t))
W('09-state-order.puml', state('09-state-order.py', 'Figure 10. Order.order_status'))
W('10-state-production.puml', state('10-state-production.py', 'Figure 11. production_status'))
w = load('11-screen-flow-web.py'); W('11-screen-flow-web.puml', screens('11-screen-flow-web.py', 'Figure 11. Website', w.SCREENS, w.EDGES, w.DIALOGS))
d = load('12-screen-flow-desktop.py'); W('12-screen-flow-desktop.puml', screens('12-screen-flow-desktop.py', 'Figure 12. Desktop app', d.S, d.E))
