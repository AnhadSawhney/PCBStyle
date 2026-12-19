# summarize kicad-cli DRC json: drcsum.py drc.json [netregex]
import json, sys, re, collections
d = json.load(open(sys.argv[1])); rx = re.compile(sys.argv[2]) if len(sys.argv) > 2 else None
u = d.get("unconnected_items", [])
def netof(desc):
    m = re.search(r"\[([^\]]+)\]", desc); return m.group(1) if m else "?"
c = collections.Counter(netof(i["items"][0]["description"]) for i in u)
print("unconnected", len(u)); print(sorted(c.items(), key=lambda x: -x[1]))
v = collections.Counter(x["type"] for x in d["violations"] if x["severity"] == "error"); print("errors", dict(v))
if rx:
    for i in u:
        if rx.search(i["items"][0]["description"]): print("U", [(it["description"][:60], round(it["pos"]["x"], 2), round(it["pos"]["y"], 2)) for it in i["items"]])
    for x in d["violations"]:
        if x["severity"] == "error" and x["type"] in ("clearance", "shorting_items", "hole_clearance", "tracks_crossing") and any(rx.search(it["description"]) for it in x["items"]):
            print("E", x["type"], [(it["description"][:60], round(it["pos"]["x"], 2), round(it["pos"]["y"], 2)) for it in x["items"]])
