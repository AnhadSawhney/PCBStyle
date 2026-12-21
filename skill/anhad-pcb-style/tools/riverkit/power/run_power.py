"""run_power.py - DC IR-drop / current-density analysis of power nets on a KiCad board (nets, sources, loads and load cases from a config JSON).

usage:
  python run_power.py INPUT OUTDIR [--config power_config.json] [--board BOARD.kicad_pcb] [--grid 0.15] [--temp 20]
                      [--cases a,b] [--plots primary|all|none]
INPUT = board dump JSON (dump.py) or a .kicad_pcb (dumped first with KiCad's python into OUTDIR/board_dump.json).
Stackup (copper thickness, dielectric gaps) is read from the .kicad_pcb (--board, or INPUT when it is a board file).
Outputs (OUTDIR): summary.json, summary.md, and per <case>/<net>: drops.csv, hotspots.csv, vias.csv, cuts.csv, J.npz, J_<layer>.png
plus <case>/roundtrip.csv.  See README.md.
"""
import argparse, csv, json, math, os, subprocess, sys, time
import numpy as np
from scipy import ndimage
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import powerlib as P

KICAD_PY = os.environ.get('PCBKIT_KICAD_PY') or r'C:\Program Files\KiCad\10.0\bin\python.exe'


def parse_set(s):
    out = []
    for part in str(s).split(','):
        part = part.strip()
        if '-' in part: a, b = part.split('-'); out += list(range(int(a), int(b) + 1))
        elif part: out.append(int(part))
    return out


def load_input(path, outdir):
    if path.lower().endswith('.kicad_pcb'):
        dj = os.path.join(outdir, 'board_dump.json')
        subprocess.check_call([KICAD_PY, '-I', os.path.join(HERE, '..', 'dump.py'), path, dj], stdout=subprocess.DEVNULL)
        return json.load(open(dj)), path
    return json.load(open(path)), None


def plot_layer(M, dens, hot, l, title, path, srcs, sinks, cuts, edges, vmax, lim):
    import matplotlib; matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    J = np.ma.masked_where(~dens[l]['mask'] | (dens[l]['J'] <= 0), dens[l]['J'])
    ext = [M.x0, M.x0 + M.W * M.g, M.y0 + M.H * M.g, M.y0]
    fig, ax = plt.subplots(figsize=(16, 9.2), dpi=100); ax.set_facecolor('#18181c')
    im = ax.imshow(J, extent=ext, cmap='inferno', vmin=0, vmax=vmax, interpolation='nearest')
    ax.add_collection(LineCollection([[(e[0], e[1]), (e[2], e[3])] for e in edges], colors='#5cf', linewidths=0.8))
    for name, (p1, p2) in cuts.items():
        ax.plot([p1[0], p2[0]], [p1[1], p2[1]], '--', color='#9f9', lw=0.8); ax.text(p2[0], p2[1], name, color='#9f9', fontsize=6)
    for lab, x, y in srcs: ax.plot(x, y, 's', mfc='none', mec='#3f3', ms=7); ax.text(x + 1, y - 1, lab, color='#3f3', fontsize=6)
    ax.plot([s[1] for s in sinks], [s[2] for s in sinks], 'o', mfc='none', mec='#4cf', ms=3)
    k = 0
    for h in hot:
        if h['layer'] != l: continue
        k += 1
        if k > 6: break
        ax.add_patch(plt.Circle((h['x'], h['y']), 1.6, fill=False, ec='#f33' if h['ratio'] > 1 else 'w', lw=1.2))
        ax.text(h['x'] + 1.8, h['y'] + 1.8, 'H%d %.2fA/mm w=%.1f' % (h['rank'], h['J_A_per_mm'], h['neck_width_mm']), color='w', fontsize=6)
    ax.set_xlim(ext[0], ext[1]); ax.set_ylim(ext[2], ext[3]); ax.set_aspect('equal'); ax.set_title(title, fontsize=10)
    cb = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.01); cb.set_label('|J| A per mm width (smoothed); IPC-2221 ref limit %.2f A/mm @2mm' % lim)
    fig.tight_layout(); fig.savefig(path); plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input'); ap.add_argument('outdir')
    ap.add_argument('--config', default='power_config.json', help='nets, sources, loads, load cases, cut lines (start from power_config.example.json)')
    ap.add_argument('--board'); ap.add_argument('--grid', type=float); ap.add_argument('--temp', type=float)
    ap.add_argument('--cases'); ap.add_argument('--plots', default='primary', choices=['primary', 'all', 'none'])
    ap.add_argument('--nets', help='comma list; default = every net in the config')
    a = ap.parse_args()
    t0 = time.time(); os.makedirs(a.outdir, exist_ok=True)
    cfg = json.load(open(a.config))
    a.nets = a.nets or ','.join(cfg['nets'])
    RT = cfg.get('roundtrip') or [n for n in cfg['nets']][:2]      # [supply net, return net] for roundtrip.csv
    D, boardfile = load_input(a.input, a.outdir)
    boardfile = a.board or boardfile
    g = a.grid or cfg['grid_mm']; temp = a.temp if a.temp is not None else cfg['temp_C']
    rho = P.RHO20 * (1 + P.ALPHA * (temp - 20.0))
    layers = D['layers']
    cu, gaps = ({}, [])
    if boardfile: cu, gaps = P.read_stackup(boardfile)
    t = {l: (cu.get(l) or cfg['copper_mm_default']) for l in layers}
    if len(gaps) != len(layers) - 1: gaps = [0.2] * (len(layers) - 1); stack_src = 'DEFAULT (no stackup read): 0.2 mm gaps'
    else: stack_src = 'read from %s' % os.path.basename(boardfile)
    print('stackup (%s): copper %s  gaps %s' % (stack_src, {l: round(v * 1000) for l, v in t.items()}, gaps))
    region = P.board_region(D)
    csets = {k: parse_set(v) for k, v in cfg['connector_sets'].items()}
    conns = parse_set(cfg['connectors'])
    fps = {f['ref']: f for f in D['fps']}
    cases = cfg['cases'] if not a.cases else {k: cfg['cases'][k] for k in a.cases.split(',')}
    plot_cases = list(cases) if a.plots == 'all' else (cfg.get('plot_cases', list(cases)[:1]) if a.plots == 'primary' else [])
    plot_cases = [c for c in plot_cases if c in cases]
    summary = dict(meta=dict(input=os.path.abspath(a.input), board=boardfile, grid_mm=g, temp_C=temp, rho_ohm_m=rho, copper_mm=t, gaps_mm=gaps,
                             stackup_source=stack_src, region=region, config=cfg, delta_T_C=cfg['delta_T_C'], smooth_mm=cfg['smooth_mm']), cases={})
    for c in cases: summary['cases'][c] = {}
    cuts = {k: (v['p1'], v['p2']) for k, v in cfg['cut_lines'].items()}
    store = {}      # (case, net) -> per-connector rows for the roundtrip table
    for net in a.nets.split(','):
        nc = cfg['nets'][net]; tn = time.time()
        M = P.build(D, net, g, region, t, gaps, rho, cfg['plating_mm']); P.assemble(M)
        print('[%s] grid %.3f mm %dx%d, %d nodes, %d via/PTH barrels, build %.1fs' % (net, g, M.W, M.H, M.N, len(M.via_defs), time.time() - tn))
        # sources
        src_nodes, src_ref_of = [], []
        src_pos = []
        for ref in nc['source_refs']:
            ks = [k for k, p in enumerate(M.pads) if p['ref'] == ref]
            nodes = [n for k in ks for n in P.pad_nodes(M, k)]
            if not nodes: raise SystemExit('source %s has no copper on net %s' % (ref, net))
            src_nodes += nodes; src_ref_of += [ref] * len(nodes)
            src_pos.append((ref, fps[ref]['x'], fps[ref]['y']) if ref in fps else (ref, M.pads[ks[0]]['x'], M.pads[ks[0]]['y']))
        src_nodes = np.array(src_nodes, np.int64); src_ref_of = np.array(src_ref_of)
        F = P.Factor(M, src_nodes); print('  factor %.1fs' % F.factor_s)
        # loads
        loads = {}
        for n in conns:
            ref = nc['load_ref'].format(n=n)
            ks = [k for k, p in enumerate(M.pads) if p['ref'] == ref and p['num'] == nc['load_pad']]
            if not ks: loads[n] = None; continue
            k = ks[0]; nodes = P.pad_nodes(M, k)
            loads[n] = dict(ref=ref, pad=nc['load_pad'], k=k, nodes=np.array(nodes, np.int64), x=M.pads[k]['x'], y=M.pads[k]['y'],
                            layer=(list(M.pad_cells[k].keys()) or [None])[0])
        # connectivity diagnostics (independent of the load case)
        lab = {l: ndimage.label(M.masks[l])[0] for l in M.layers}
        srclab = {l: set() for l in M.layers}
        for ref in nc['source_refs']:
            for k, p in enumerate(M.pads):
                if p['ref'] == ref:
                    for l, (ii, jj) in M.pad_cells[k].items(): srclab[l] |= set(lab[l][jj, ii].tolist())
        via_by_lab = {l: {} for l in M.layers}
        for v in M.via_defs:
            ci, cj = v['cells'][0]
            for l in v['layers']:
                lb_ = int(lab[l][cj, ci]); via_by_lab[l][lb_] = via_by_lab[l].get(lb_, 0) + 1
        diag = {}
        for n, ld in loads.items():
            if ld is None: continue
            conn = bool(len(ld['nodes'])) and bool(F.incomp[ld['nodes']].all())
            l = ld['layer']; ii, jj = M.pad_cells[ld['k']][l]; lb_ = int(lab[l][jj[0], ii[0]])
            area = float((lab[l] == lb_).sum()) * g * g
            diag[n] = dict(connected=conn, layer=l, island_mm2=round(area, 1), ties=via_by_lab[l].get(lb_, 0), direct_to_source=lb_ in srclab[l])
        orphan = []
        for k, p in enumerate(M.pads):
            nodes = P.pad_nodes(M, k)
            if not nodes:
                if p['x'] < region[0] or p['x'] > region[2]: continue      # off-board part (ignored)
                orphan.append('%s.%s (no copper cells)' % (p['ref'], p['num'])); continue
            if not F.incomp[nodes].all(): orphan.append('%s.%s' % (p['ref'], p['num']))
        # exclusion mask for hotspots: terminals + barrels, dilated 0.6 mm
        excl = {l: np.zeros((M.H, M.W), bool) for l in M.layers}
        for n, ld in loads.items():
            if ld is not None:
                for l, (ii, jj) in M.pad_cells[ld['k']].items(): excl[l][jj, ii] = True
        for ref in nc['source_refs']:
            for k, p in enumerate(M.pads):
                if p['ref'] == ref:
                    for l, (ii, jj) in M.pad_cells[k].items(): excl[l][jj, ii] = True
        for v in M.via_defs:
            for l in v['layers']:
                for (i, j) in v['cells']: excl[l][j, i] = True
        r = max(1, int(round(0.6 / g)))
        for l in M.layers: excl[l] = ndimage.binary_dilation(excl[l], iterations=r)
        nb = P.Neighbours(D, net)
        Lfull = None
        for cname, case in cases.items():
            tc = time.time()
            amps = {n: 0.0 for n in conns}
            for ld in case['loads']:
                for n in csets[ld['set']]: amps[n] = amps.get(n, 0) + ld['amps_each']
            inj = np.zeros(M.N)
            for n, ld in loads.items():
                if ld is None or amps.get(n, 0) == 0 or not len(ld['nodes']): continue
                inj[ld['nodes']] += nc['sign'] * amps[n] / len(ld['nodes'])
            V, res = F.solve(inj)
            ec = P.edge_currents(M, V)
            dens = P.current_density(M, ec, F.incomp, cfg['smooth_mm'])
            od = os.path.join(a.outdir, cname, net.replace('+', 'p')); os.makedirs(od, exist_ok=True)
            # ---- per-connector table
            rows = []
            for n in conns:
                ld = loads[n]
                if ld is None:
                    rows.append(dict(connector=n, ref='%s' % nc['load_ref'].format(n=n), pad=nc['load_pad'], amps=amps[n], status='NO PAD')); continue
                dg = diag[n]
                row = dict(connector=n, ref=ld['ref'], pad=ld['pad'], x=round(ld['x'], 2), y=round(ld['y'], 2), layer=ld['layer'], amps=round(amps[n], 4),
                           island_mm2=dg['island_mm2'], vias_in_island=dg['ties'], direct_to_source=dg['direct_to_source'])
                if dg['connected']:
                    v = float(V[ld['nodes']].mean())
                    drop = abs(v) * 1000
                    row.update(status='ok', drop_mV=round(drop, 3), R_mohm=round(drop / amps[n], 3) if amps[n] else '')
                else:
                    row.update(status='NOT CONNECTED', drop_mV='', R_mohm='')
                rows.append(row)
            flds = ['connector', 'ref', 'pad', 'x', 'y', 'layer', 'amps', 'drop_mV', 'R_mohm', 'status', 'island_mm2', 'vias_in_island', 'direct_to_source']
            with open(os.path.join(od, 'drops.csv'), 'w', newline='') as f:
                w = csv.DictWriter(f, flds, extrasaction='ignore'); w.writeheader(); w.writerows(rows)
            store[(cname, net)] = rows
            okrows = [r_ for r_ in rows if r_.get('status') == 'ok' and r_['amps'] > 0]
            worst = max(okrows, key=lambda r_: r_['drop_mV']) if okrows else None
            # ---- source currents
            if Lfull is None:
                import scipy.sparse as sp
                deg = np.asarray(M.Aadj.sum(axis=1)).ravel(); Lfull = (sp.diags(deg) - M.Aadj).tocsr()
            Is = (Lfull @ V)
            srcI = {ref: round(float(abs(Is[src_nodes[src_ref_of == ref]].sum())), 3) for ref in nc['source_refs']}
            totalI = float(sum(amps.values()))
            Pw = float(inj @ V)
            # ---- vias
            vc = P.via_currents(M, V)
            for v in vc:
                ar = math.pi * (v['drill'] + cfg['plating_mm']) * cfg['plating_mm']
                v['I_limit_A'] = round(P.ipc2221_limit_a(ar / M.t['In1.Cu'], M.t['In1.Cu'], False, cfg['delta_T_C']), 3)
                v['I_A'] = round(v['I_A'], 4)
            vc.sort(key=lambda v: -v['I_A']); vtop = vc[:20]
            with open(os.path.join(od, 'vias.csv'), 'w', newline='') as f:
                w = csv.DictWriter(f, ['kind', 'ref', 'x', 'y', 'drill', 'I_A', 'I_limit_A', 'peak_segment', 'layers'], extrasaction='ignore'); w.writeheader()
                for v in vtop: v = dict(v, x=round(v['x'], 2), y=round(v['y'], 2)); w.writerow(v)
            # ---- hotspots
            hot = P.find_hotspots(M, dens, nb, excl, t, 10, 1.5, cfg['delta_T_C'])[:20]
            for k, h in enumerate(hot): h['rank'] = k + 1
            with open(os.path.join(od, 'hotspots.csv'), 'w', newline='') as f:
                w = csv.DictWriter(f, ['rank', 'layer', 'x', 'y', 'J_A_per_mm', 'neck_width_mm', 'I_cross_A', 'I_limit_A', 'ratio', 'res_limited', 'kind', 'bounded_by'], extrasaction='ignore')
                w.writeheader(); w.writerows(hot)
            # ---- cut lines
            cutres = {}
            for cn, (p1, p2) in cuts.items():
                cr = P.cut_crossing(M, ec, p1, p2); cutres[cn] = {l: dict(signed_A=round(s, 3), abs_A=round(ab, 3)) for l, (s, ab) in cr.items()}
            with open(os.path.join(od, 'cuts.csv'), 'w', newline='') as f:
                w = csv.writer(f); w.writerow(['cut', 'p1', 'p2'] + ['%s_signed_A' % l for l in M.layers] + ['total_signed_A', 'total_abs_A'])
                for cn, (p1, p2) in cuts.items():
                    w.writerow([cn, p1, p2] + [cutres[cn][l]['signed_A'] for l in M.layers] +
                               [round(sum(cutres[cn][l]['signed_A'] for l in M.layers), 3), round(sum(cutres[cn][l]['abs_A'] for l in M.layers), 3)])
            np.savez_compressed(os.path.join(od, 'J.npz'), meta=np.array([M.x0, M.y0, M.g]), **{l.replace('.', '_'): dens[l]['J'].astype(np.float32) for l in M.layers})
            # ---- plots
            if cname in plot_cases:
                vmax = max(float(np.percentile(np.concatenate([dens[l]['J'][dens[l]['mask']] for l in M.layers if dens[l]['mask'].any()]), 99.9)), 0.5)
                for l in M.layers:
                    if not M.masks[l].any(): continue
                    lim = P.ref_limit_per_mm(M.t[l], l in ('F.Cu', 'B.Cu'), 2.0, cfg['delta_T_C'])
                    title = '%s  %s  case %s  (%.1f A total, worst drop %s mV, grid %.2f mm, %.0f um Cu)' % (net, l, cname, totalI, worst['drop_mV'] if worst else '-', g, M.t[l] * 1000)
                    plot_layer(M, dens, hot, l, title, os.path.join(od, 'J_%s.png' % l.replace('.', '')), src_pos,
                               [(0, ld['x'], ld['y']) for ld in loads.values() if ld], cuts, D['edges'], vmax, lim)
            summary['cases'][cname][net] = dict(
                total_A=round(totalI, 3), max_drop_mV=worst['drop_mV'] if worst else None, worst_connector=worst['ref'] if worst else None,
                mean_drop_mV=round(float(np.mean([r_['drop_mV'] for r_ in okrows])), 3) if okrows else None, dissipation_W=round(Pw, 4),
                source_currents_A=srcI, solver_residual=float(res), max_J_A_per_mm={l: round(float(dens[l]['J'].max()), 2) for l in M.layers},
                connectors={str(r_['connector']): r_.get('drop_mV') for r_ in rows}, hotspots=hot, vias_top20=vtop, cuts=cutres,
                not_connected=[r_['ref'] for r_ in rows if r_.get('status') == 'NOT CONNECTED'],
                surface_only=[r_['ref'] for r_ in rows if r_.get('status') == 'ok' and r_['vias_in_island'] == 0],
                thin_tie=[(r_['ref'], r_['vias_in_island'], r_['island_mm2'], r_['direct_to_source']) for r_ in rows if r_.get('status') == 'ok' and r_['vias_in_island'] <= 2 and not r_['direct_to_source']],
                orphan_pads=orphan, orphan_count=len(orphan), copper_cells={l: int(M.masks[l].sum()) for l in M.layers})
            print('  case %-18s %.1f A  max drop %s mV (%s)  P=%.3f W  src %s  resid %.1e  [%.0fs]' % (
                cname, totalI, worst['drop_mV'] if worst else None, worst['ref'] if worst else None, Pw, srcI, res, time.time() - tc))
    # ---- roundtrip tables
    for cname in cases:
        if len(RT) == 2 and (cname, RT[0]) in store and (cname, RT[1]) in store:
            r5 = {r_['connector']: r_ for r_ in store[(cname, RT[0])]}; rg = {r_['connector']: r_ for r_ in store[(cname, RT[1])]}
            with open(os.path.join(a.outdir, cname, 'roundtrip.csv'), 'w', newline='') as f:
                w = csv.writer(f); w.writerow(['connector', 'amps', 'drop_%s_mV' % RT[0], 'rise_%s_mV' % RT[1], 'roundtrip_mV', 'status_%s' % RT[0], 'status_%s' % RT[1]])
                for n in conns:
                    d5, dg = r5[n].get('drop_mV', ''), rg[n].get('drop_mV', '')
                    w.writerow([n, r5[n]['amps'], d5, dg, round(d5 + dg, 3) if d5 != '' and dg != '' else '', r5[n].get('status'), rg[n].get('status')])
    summary['meta']['runtime_s'] = round(time.time() - t0, 1)
    json.dump(summary, open(os.path.join(a.outdir, 'summary.json'), 'w'), indent=1)
    write_md(summary, os.path.join(a.outdir, 'summary.md'))
    print('done in %.0fs -> %s' % (time.time() - t0, a.outdir))


def write_md(S, path):
    L = ['# Power analysis summary', '', 'input: `%s`' % S['meta']['input'], 'grid %.2f mm, T=%s C, stackup %s' % (S['meta']['grid_mm'], S['meta']['temp_C'], S['meta']['stackup_source']), '']
    for cname, nets in S['cases'].items():
        L.append('## case %s' % cname)
        for net, r in nets.items():
            L.append('### %s: %.1f A, max drop %s mV at %s (mean %s), P=%.3f W' % (net, r['total_A'], r['max_drop_mV'], r['worst_connector'], r['mean_drop_mV'], r['dissipation_W']))
            L.append('source currents: %s' % r['source_currents_A'])
            if r['not_connected']: L.append('NOT CONNECTED loads: %s' % r['not_connected'])
            if r['surface_only']: L.append('loads with no via/PTH in their same-layer copper island (surface-only): %s' % r['surface_only'])
            if r['thin_tie']: L.append('loads tied to other layers by <=2 vias (ref, vias, island mm2, direct): %s' % r['thin_tie'])
            L.append('orphan pads on net (not connected to sources): %d' % r['orphan_count'])
            L.append('top hotspots:')
            for h in r['hotspots'][:8]:
                L.append('- H%d %s (%.1f, %.1f) J=%.2f A/mm, neck %.1f mm%s, %.2f A vs %.2f A limit (%.0f%%), %s, bounded by %s' % (
                    h['rank'], h['layer'], h['x'], h['y'], h['J_A_per_mm'], h['neck_width_mm'], ' (grid-limited)' if h['res_limited'] else '', h['I_cross_A'], h['I_limit_A'], h['ratio'] * 100, h['kind'], h['bounded_by']))
            L.append('')
    open(path, 'w').write('\n'.join(L))


if __name__ == '__main__':
    main()
