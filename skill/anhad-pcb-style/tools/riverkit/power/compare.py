"""compare.py BASE_DIR NEW_DIR [--case NAME] [--top 15] - compare two run_power.py runs.
Prints per-connector drop deltas (per net, per case), worst-case change, source-current / dissipation changes,
cut-line current changes, and new / worsened hotspots (hotspot list entries are looked up in the other run's J field)."""
import argparse, json, os, sys
import numpy as np


def load(d):
    return json.load(open(os.path.join(d, 'summary.json')))


def Jfield(d, case, net, layer):
    f = os.path.join(d, case, net.replace('+', 'p'), 'J.npz')
    z = np.load(f); return z['meta'], z[layer.replace('.', '_')]


def Jat(d, case, net, layer, x, y, rad=1.0):
    meta, J = Jfield(d, case, net, layer); x0, y0, g = meta
    i = int((x - x0) / g); j = int((y - y0) / g); r = int(rad / g)
    return float(J[max(0, j - r):j + r + 1, max(0, i - r):i + r + 1].max())


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('base'); ap.add_argument('new')
    ap.add_argument('--case'); ap.add_argument('--top', type=int, default=15); ap.add_argument('--tol', type=float, default=0.10)
    a = ap.parse_args()
    B, N = load(a.base), load(a.new)
    for k in ('grid_mm', 'temp_C'):
        if B['meta'][k] != N['meta'][k]: print('WARNING: %s differs (%s vs %s) - numbers not strictly comparable' % (k, B['meta'][k], N['meta'][k]))
    if B['meta']['copper_mm'] != N['meta']['copper_mm']: print('WARNING: copper thickness differs')
    cases = [a.case] if a.case else [c for c in B['cases'] if c in N['cases']]
    for c in cases:
        print('\n================ case %s ================' % c)
        for net in B['cases'][c]:
            b, n = B['cases'][c][net], N['cases'][c][net]
            print('\n--- %s: total %.1f A | max drop %s -> %s mV (%s -> %s) | mean %s -> %s | P %s -> %s W' % (
                net, n['total_A'], b['max_drop_mV'], n['max_drop_mV'], b['worst_connector'], n['worst_connector'], b['mean_drop_mV'], n['mean_drop_mV'],
                b['dissipation_W'], n['dissipation_W']))
            print('    source currents  base %s\n                     new %s' % (b['source_currents_A'], n['source_currents_A']))
            for key, lab in (('not_connected', 'NOT CONNECTED'), ('orphan_count', 'orphan pads')):
                if b[key] != n[key]: print('    %s: %s -> %s' % (lab, b[key], n[key]))
            rows = []
            for cn, bv in b['connectors'].items():
                nv = n['connectors'].get(cn)
                if bv in (None, '') or nv in (None, ''):
                    if bv != nv: rows.append((1e9, cn, bv, nv))
                    continue
                rows.append((nv - bv, cn, bv, nv))
            rows.sort(key=lambda r: -abs(r[0]) if r[0] < 1e8 else -1e12)
            print('    per-connector drop change (mV), largest %d of %d:' % (a.top, len(rows)))
            for d, cn, bv, nv in rows[:a.top]:
                print('      conn %-3s  %8s -> %-8s  %+7.3f mV' % (cn, bv, nv, d) if d < 1e8 else '      conn %-3s  %s -> %s  (connectivity changed)' % (cn, bv, nv))
            dd = [r[0] for r in rows if r[0] < 1e8]
            if dd: print('    delta summary: mean %+.3f mV, min %+.3f, max %+.3f mV' % (np.mean(dd), min(dd), max(dd)))
            # cuts
            ch = []
            for cn in b['cuts']:
                for l in b['cuts'][cn]:
                    s0, s1 = b['cuts'][cn][l]['abs_A'], n['cuts'][cn][l]['abs_A']
                    if abs(s1 - s0) > 0.25: ch.append((abs(s1 - s0), cn, l, s0, s1))
            if ch:
                print('    cut-line |I| changes > 0.25 A:')
                for _, cn, l, s0, s1 in sorted(ch, reverse=True)[:10]: print('      %-26s %-6s %6.2f -> %6.2f A' % (cn, l, s0, s1))
            # hotspots: new/worsened
            print('    hotspots (new-run list; J now vs base J within 1 mm):')
            for h in n['hotspots'][:a.top]:
                jb = Jat(a.base, c, net, h['layer'], h['x'], h['y']) if B['meta']['grid_mm'] == N['meta']['grid_mm'] else float('nan')
                jw = Jat(a.new, c, net, h['layer'], h['x'], h['y'])          # same 1 mm window in both runs
                tag = 'NEW' if jb < 0.5 * jw else ('WORSE' if jw > (1 + a.tol) * jb else ('better' if jw < (1 - a.tol) * jb else 'same'))
                print('      H%-2d %-6s (%6.1f,%6.1f) J(1mm max) %.2f (base %.2f) %-6s w=%.1f mm %3.0f%% of limit  %s' % (
                    h['rank'], h['layer'], h['x'], h['y'], jw, jb, tag, h['neck_width_mm'], 100 * h['ratio'], h['bounded_by']))
            # base hotspots that went away
            gone = []
            for h in b['hotspots'][:a.top]:
                jn = Jat(a.new, c, net, h['layer'], h['x'], h['y']) if B['meta']['grid_mm'] == N['meta']['grid_mm'] else float('nan')
                if jn < 0.6 * h['J_A_per_mm']: gone.append('%s (%.1f,%.1f) %.2f -> %.2f' % (h['layer'], h['x'], h['y'], h['J_A_per_mm'], jn))
            if gone: print('    base hotspots relieved: ' + '; '.join(gone))
            # field-wide worsening
            wl = []
            for l in b['copper_cells'] if 'copper_cells' in b else []:
                pass
            from scipy import ndimage
            for l in B['meta']['copper_mm']:
                try:
                    mb, Jb = Jfield(a.base, c, net, l); mn, Jn = Jfield(a.new, c, net, l)
                except Exception: continue
                if Jb.shape != Jn.shape: continue
                bad = (Jn > 1.25 * Jb) & (Jn > 0.8)
                lab, nl = ndimage.label(ndimage.binary_dilation(bad, iterations=3))
                for k in range(1, nl + 1):
                    m = (lab == k) & bad
                    if m.sum() < 4: continue
                    j, i = np.unravel_index(np.argmax(np.where(m, Jn, 0)), Jn.shape)
                    wl.append((float(Jn[j, i]), l, mn[0] + (i + .5) * mn[2], mn[1] + (j + .5) * mn[2], float(Jb[j, i])))
            wl.sort(reverse=True)
            if wl:
                print('    field-wide regions where |J| grew >25%% and exceeds 0.8 A/mm (%d):' % len(wl))
                for Jn_, l, x, y, Jb_ in wl[:a.top]: print('      %-6s (%6.1f,%6.1f)  %.2f A/mm (base %.2f)' % (l, x, y, Jn_, Jb_))
            # vias
            bv = {(v['x'], v['y'], v['ref']): v['I_A'] for v in b['vias_top20']}
            nv_ = [(v['I_A'], v) for v in n['vias_top20'] if bv.get((v['x'], v['y'], v['ref']), 0) < 0.8 * v['I_A']]
            if nv_:
                print('    vias newly in top-20 or >25%% more loaded:')
                for I, v in nv_[:8]: print('      %s (%.2f,%.2f) %.3f A (limit %.2f)' % (v['ref'], v['x'], v['y'], I, v['I_limit_A']))


if __name__ == '__main__': main()
