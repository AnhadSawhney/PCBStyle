# Classify current CC tracks/vias by provenance; write geom subsets + uuid lists.
import json, sys, collections
W = "reports_and_nets/cc_work/"
cur = json.load(open(W + "cc0.json")); base = json.load(open(W + "cc_bccefe3.json")); gem = json.load(open(W + "cc_6584784.json"))
r = lambda v: round(v, 3)
def tk(t):
    a, b = (r(t[1]), r(t[2])), (r(t[3]), r(t[4]))
    return (t[0], min(a, b), max(a, b), r(t[5]), t[6])
vk = lambda v: (r(v[0]), r(v[1]), r(v[2]), v[3])
bt = {tk(t) for t in base["tracks"]}; gt = {tk(t) for t in gem["tracks"]}
bv = {vk(v) for v in base["vias"]}; gv = {vk(v) for v in gem["vias"]}
prov = {}
for t in cur["tracks"]:
    k = tk(t); prov[t[7]] = "human" if k in bt else ("gemini" if k in gt else "cleanup")
for v in cur["vias"]:
    k = vk(v); prov[v[4]] = "human" if k in bv else ("gemini" if k in gv else "cleanup")
json.dump(prov, open(W + "prov.json", "w"))
cnt = collections.Counter((t[0], prov[t[7]]) for t in cur["tracks"]); print(sorted(cnt.items()))
print(collections.Counter(prov[v[4]] for v in cur["vias"]))
# human+cleanup only view
keep = dict(cur); keep["tracks"] = [t for t in cur["tracks"] if prov[t[7]] != "gemini"]; keep["vias"] = [v for v in cur["vias"] if prov[v[4]] != "gemini"]
json.dump(keep, open(W + "cc_nogemini.json", "w"))
gonly = dict(cur); gonly["tracks"] = [t for t in cur["tracks"] if prov[t[7]] == "gemini"]; gonly["vias"] = [v for v in cur["vias"] if prov[v[4]] == "gemini"]
json.dump(gonly, open(W + "cc_geminionly.json", "w"))
