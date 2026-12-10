"""Compare two KiCad s-expression netlists: nets (ref, pin) and components (value, footprint, fields).

Exits 0 when both match, 1 when anything changed. Standard library only.
"""
import re
import sys

TOKEN = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+')


def parse(text):
    toks = TOKEN.findall(text)
    pos = 0

    def rd():
        nonlocal pos
        tk = toks[pos]
        pos += 1
        if tk == "(":
            out = []
            while toks[pos] != ")":
                out.append(rd())
            pos += 1
            return out
        return tk.strip('"')
    return rd()


def kids(node, key):
    return [c for c in node if isinstance(c, list) and c and c[0] == key]


def load(path):
    root = parse(open(path, encoding="utf-8").read())
    nets = {}
    for n in kids(kids(root, "nets")[0], "net"):
        nets[kids(n, "name")[0][1]] = sorted((kids(x, "ref")[0][1], kids(x, "pin")[0][1]) for x in kids(n, "node"))
    comps = {}
    for c in kids(kids(root, "components")[0], "comp"):
        fields = {}
        for fs in kids(c, "fields"):
            for f in kids(fs, "field"):
                fields[kids(f, "name")[0][1]] = f[-1] if isinstance(f[-1], str) else ""
        fp = kids(c, "footprint")
        comps[kids(c, "ref")[0][1]] = (kids(c, "value")[0][1], fp[0][1] if fp else None, fields)
    return nets, comps


if len(sys.argv) != 3:
    sys.exit("usage: netdiff.py before.net after.net  (kicad-cli sch export netlist output)")
a, ca = load(sys.argv[1])
b, cb = load(sys.argv[2])
print(f"nets {len(a)} -> {len(b)}, identical: {a == b}; components {len(ca)} -> {len(cb)}, identical: {ca == cb}")
for k in sorted(set(a) | set(b)):
    if a.get(k) != b.get(k):
        print("NET DIFF", k, a.get(k), "->", b.get(k))
for k in sorted(set(ca) | set(cb)):
    if ca.get(k) != cb.get(k):
        print("COMP DIFF", k, ca.get(k), "->", cb.get(k))
sys.exit(0 if (a == b and ca == cb) else 1)
