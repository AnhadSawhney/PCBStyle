"""CC RE_N_1..5 on B.Cu: SR outputs (after re_map1 permutation) -> right-column cells (x=215.2).
Parallel 45-deg NE diagonals; RE_N_5 climbs centred between C100.2 and the x=215.2 via column.
usage: cc_re15_bcu.py out.json"""
import json, sys
L = 'B.Cu'; W = 0.25
P = lambda n, pts: {'layer': L, 'net': n, 'w': W, 'pts': [[round(x, 4), round(y, 4)] for x, y in pts]}
paths = [
    P('/RE_N_1', [(198.1, 223.2), (198.3, 223.4), (215.2, 223.4)]),
    P('/RE_N_2', [(198.1, 216.8), (202.0, 212.9), (215.2, 212.9)]),
    P('/RE_N_3', [(195.7, 214.4), (410.1 - 202.85, 202.85), (214.75, 202.85), (215.2, 202.4)]),   # clear +5V_FPGA via row y=202.2
    P('/RE_N_4', [(198.1, 210.4), (198.1, 208.85), (215.05, 191.9), (215.2, 191.9)]),   # clear U28 NPTH peg
    P('/RE_N_5', [(195.5, 210.4), (214.15, 405.9 - 214.15), (214.15, 182.45), (215.2, 181.4)]),
]
json.dump({'paths': paths}, open(sys.argv[1], 'w'), indent=0)
