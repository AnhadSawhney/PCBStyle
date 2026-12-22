"""Merge several specs into one, so that a board gets ONE apply (apply_board.py deletes first, then adds).
Applying specs one after another can leave a short in an intermediate board (a new via on a track that a later spec deletes);
KiCad then renames the shorted item to the net of the cluster it touches when connectivity is rebuilt.
usage: merge.py out.json spec1.json spec2.json ..."""
import json, sys
out = {}
for fn in sys.argv[2:]:
    for k, v in json.load(open(fn)).items():
        if isinstance(v, list): out.setdefault(k, []).extend(v)
        elif k in out and out[k] != v: raise SystemExit('conflicting key %s in %s' % (k, fn))
        else: out[k] = v
if 'delete_uuids' in out: out['delete_uuids'] = sorted(set(out['delete_uuids']))
json.dump(out, open(sys.argv[1], 'w')); print({k: len(v) for k, v in out.items() if isinstance(v, list)})
