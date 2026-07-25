#!/usr/bin/env python3
"""
zkML-on-Nock v4: advice-witnessed constraint circuits (op6-free).

Instead of computing the network in the formula (no fan-out: every reuse
of a computed value duplicates its subtree, exponential for accumulator
chains), every intermediate value is a *witness* in the boot subject and
the formula is ONE grand op5 comparing a tuple of check-expressions with
a mirror region of the subject:

    subject  =  [ slots-tree  mirror-tree ]      (axes 2 and 3)
    formula  =  [ [5 LHS-tuple [0 3]]  outputs ] (autocons)

  * LHS-tuple : balanced cons tree of check exprs (op0/op4/op5 only).
  * [0 3]     : ONE read of the mirror region, shaped exactly like the
                LHS tuple; leaf ci holds the value check ci must produce.
  * a mirror leaf is also *storage*: later exprs read it by axis, so
    "advice defined by expression E" costs nothing beyond E's check.
    op5 results are bits by construction => bit-pinning is free.

Soundness discipline (validated by probes p1..p6 + verifier runs):
  R1 all op0 reads hit the boot subject (no op2/7/8 at all);
  R2 every formula position evaluated exactly once (no op6 anywhere),
     so sharing of reads/subexprs is unrestricted;
  R3 loop-free.

Audit contract (verifier-side, O(|s|) scan, no network execution):
  slots-tree = [consts x-raw advice]; mirror leaves are either
  'auditor' (indicator values: fixed public boolean functions of x and
  the weights; canonical zeros) or 'advice' (prover data pinned by the
  circuit). Auditor checks consts, x-raw, the auditor mirror leaves, and
  that the formula equals the canonical circuit for the public net.

Encodings:
  MAC groups (input layer), k bits/group, weights folded into indicators:
    acc' = acc + v_g, v_g in [0..k]:
    check_i:  EQ(acc', INC^i(acc)) == [v_g != i]   (auditor mirror)
  Hidden-layer steps (targets are witnessed bits h):
    EQ( EQ(acc',acc),      [h == 0-ish expr] ) == 0
    EQ( EQ(acc',INC(acc)), [h == 1-ish expr] ) == 0
  Threshold h = [s >= t], s in [0..n], m = ceil(log2(n+1)), K = 2^m - t:
    q-chain q_i = q_{i-1} + z_i 2^i with
    A_i: EQ(q_i, q_{i-1})                       mirror z_i   (bit, free)
    B_i: EQ( A_i-expr, NOT EQ(q_i, q_{i-1}+2^i) ) == 0  (forces the step)
    end: EQ(q_m, INC^K(s)) == 0;   h = mirror(A_m).
"""
import sys, math, random, time, os, re, subprocess
sys.setrecursionlimit(400000)
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from nockml import jam, cue

ROSWELL = "/Users/osmanoguzhankirik/Desktop/researchnockchain/nockchain/target/release/roswell"

# ---------------- noun helpers (iterative) ----------------

def cells(n):
    ct, st = 0, [n]
    while st:
        x = st.pop()
        if isinstance(x, tuple):
            ct += 1; st.append(x[0]); st.append(x[1])
    return ct

def slot_(axis, noun):
    for b in bin(axis)[3:]:
        noun = noun[0] if b == '0' else noun[1]
    return noun

def btree(leaves):
    def b(lo, hi):
        if hi - lo == 1: return leaves[lo]
        mid = (lo + hi) // 2
        return (b(lo, mid), b(mid, hi))
    assert leaves
    return b(0, len(leaves))

def btree_axes(nleaves, root):
    out = [None] * nleaves
    def b(lo, hi, ax):
        if hi - lo == 1: out[lo] = ax; return
        mid = (lo + hi) // 2
        b(lo, mid, 2 * ax); b(mid, hi, 2 * ax + 1)
    b(0, nleaves, root)
    return out

# ---------------- symbolic circuit ----------------

S = lambda i: ('S', i)          # read slot i        -> [0 slot_axis(i)]
M = lambda c: ('M', c)          # read mirror leaf c -> [0 mirror_axis(c)]

def INC(f, k=1):
    for _ in range(k): f = (4, f)
    return f

def EQ(a, b): return (5, (a, b))

class CB:
    def __init__(self):
        self.slots, self.skind = [], []
        self.checks, self.mkind = [], []     # (lhs, mirror_val)

    def slot(self, val, kind):
        self.slots.append(val); self.skind.append(kind)
        return S(len(self.slots) - 1)

    def chk(self, lhs, mval, kind):
        self.checks.append((lhs, mval)); self.mkind.append(kind)
        return M(len(self.checks) - 1)

# ---------------- network codegen ----------------

def build_net(x, layers, k_group=3):
    return build_multi([(x, layers)], k_group)

def build_multi(nets, k_group=3):
    """nets: list of (x, layers); all packed into ONE circuit/proof.
       returns subject, formula, stats dict"""
    C = CB()
    zero = C.slot(0, 'const')
    one  = C.slot(1, 'const')
    all_outs = []
    for x, layers in nets:
        all_outs.extend(_add_net(C, x, layers, k_group, zero, one))
    return _assemble(C, all_outs)

def build_layer_sums(x, W, k_group=3):
    """One MAC layer, x bits in {0,1}, rows of W in {+-1}. Outputs the RAW
       accumulators (acc_k = signed_k + nn_k, nn_k = #neg weights in row k),
       NOT thresholded. product = [valid-flag [acc_0 .. acc_{K-1}]].
       Same slot layout as build_multi: [const0 const1 x-raw... advice...]."""
    C = CB()
    zero = C.slot(0, 'const'); one = C.slot(1, 'const')
    xs = [C.slot(b, 'input') for b in x]
    cur = [(xs[i], x[i]) for i in range(len(x))]
    outs = []
    for wrow in W:
        n = len(wrow)
        acc_ref, s_val = zero, 0
        for g0 in range(0, n, k_group):
            idx = range(g0, min(g0 + k_group, n)); kg = len(idx)
            v = sum((cur[i][1] if wrow[i] > 0 else 1 - cur[i][1]) for i in idx)
            s_val += v
            acc = C.slot(s_val, 'advice')
            for i in range(kg + 1):
                C.chk(EQ(acc, INC(acc_ref, i)), 0 if v == i else 1, 'auditor')
            acc_ref = acc
        outs.append((acc_ref, s_val))
    return _assemble(C, outs)


def _add_net(C, x, layers, k_group, zero, one):
    xs = [C.slot(b, 'input') for b in x]          # raw input (audited)

    def threshold(s_ref, s_val, n_max, t):
        m = max(1, (n_max).bit_length())          # 2^m >= n_max+1
        if (1 << m) <= n_max: m += 1
        K = (1 << m) - t
        assert K >= 0 and s_val <= n_max
        z = s_val + K
        zb = [(z >> i) & 1 for i in range(m + 1)]
        assert z < (1 << (m + 1))
        # q_0 = z_0, as free advice pinned in {0,1}
        q_prev = C.slot(zb[0], 'advice')
        e_is0 = EQ(q_prev, zero)                  # 0 iff q0==0
        e_is1 = EQ(q_prev, one)                   # 0 iff q0==1
        C.chk(EQ(e_is0, EQ(e_is1, one)), 0, 'zero')   # q0 in {0,1}
        h_ref = None
        q_val = zb[0]
        for i in range(1, m + 1):
            q_val += zb[i] << i
            q = C.slot(q_val, 'advice')
            zi_ref = C.chk(EQ(q, q_prev), zb[i], 'advice')       # A_i
            C.chk(EQ(EQ(q, q_prev),
                     EQ(EQ(q, INC(q_prev, 1 << i)), one)),
                  0, 'zero')                                     # B_i
            if i == m: h_ref = zi_ref
            q_prev = q
        C.chk(EQ(q_prev, INC(s_ref, K)), 0, 'zero')              # recompose
        return h_ref, zb[m]

    cur = [(xs[i], x[i]) for i in range(len(x))]
    first = True
    for (W, T) in layers:
        nxt = []
        for wrow, t in zip(W, T):
            n = len(wrow)
            offset = sum(1 for w in wrow if w < 0)
            acc_ref, s_val = zero, 0
            if first:
                for g0 in range(0, n, k_group):
                    idx = range(g0, min(g0 + k_group, n))
                    kg = len(idx)
                    v = sum((cur[i][1] if wrow[i] > 0 else 1 - cur[i][1])
                            for i in idx)
                    s_val += v
                    acc = C.slot(s_val, 'advice')
                    for i in range(kg + 1):
                        C.chk(EQ(acc, INC(acc_ref, i)),
                              0 if v == i else 1, 'auditor')
                    acc_ref = acc
            else:
                for i in range(n):
                    h_ref, h_val = cur[i]
                    v = h_val if wrow[i] > 0 else 1 - h_val
                    s_val += v
                    acc = C.slot(s_val, 'advice')
                    Hx  = EQ(h_ref, zero)         # == h   (h pinned bit)
                    NHx = EQ(h_ref, one)          # == 1-h
                    e0 = EQ(acc, acc_ref)
                    e1 = EQ(acc, INC(acc_ref, 1))
                    if wrow[i] > 0:
                        C.chk(EQ(e0, Hx), 0, 'zero')
                        C.chk(EQ(e1, NHx), 0, 'zero')
                    else:
                        C.chk(EQ(e0, NHx), 0, 'zero')
                        C.chk(EQ(e1, Hx), 0, 'zero')
                    acc_ref = acc
            h_ref, h_val = threshold(acc_ref, s_val, n, t + offset)
            nxt.append((h_ref, h_val))
        cur, first = nxt, False
    return cur

def _assemble(C, cur):
    # ---- assemble ----
    nslots, nchk = len(C.slots), len(C.checks)
    sax = btree_axes(nslots, 2)
    max_ = btree_axes(nchk, 3)
    def subst(e):
        st = [(e, None)]
        # small trees; recursion fine
        def go(e):
            if isinstance(e, tuple):
                if e[0] == 'S': return (0, sax[e[1]])
                if e[0] == 'M': return (0, max_[e[1]])
                return (go(e[0]), go(e[1]))
            return e
        return go(e)
    lhs = btree([subst(l) for (l, _) in C.checks])
    subject = (btree(C.slots), btree([mv for (_, mv) in C.checks]))
    grand = (5, (lhs, (0, 3)))
    outs = btree([subst(r) for (r, _) in cur])
    formula = (grand, outs)
    stats = dict(nslots=nslots, nchecks=nchk,
                 mem=cells(subject) + cells(formula),
                 aud=sum(1 for k in C.mkind if k in ('auditor', 'zero')),
                 outputs=[v for (_, v) in cur])
    return subject, formula, stats

# ---------------- exact table-invariant checker + reference eval ----------------

def check_and_eval(s, f):
    """emulates fock decode/zero recording; returns product.
       asserts R1 (trivial here), R2 exactly (positions vs decode counts)."""
    decodes = {}
    def dec(k):
        decodes[k] = decodes.get(k, 0) + 1
    evals = [0]
    def run(form):
        evals[0] += 1
        op = form[0]
        if isinstance(op, tuple):
            dec((form, form[0], form[1]))
            return (run(form[0]), run(form[1]))
        arg = form[1]
        if op == 0:
            dec((form, 0, arg)); return slot_(arg, s)
        if op == 1:
            dec((form, 1, arg)); return arg
        if op == 4:
            dec((form, 4, arg)); r = run(arg)
            assert not isinstance(r, tuple); return r + 1
        if op == 5:
            dec((form, 5, arg)); dec((arg, arg[0], arg[1]))
            return 0 if run(arg[0]) == run(arg[1]) else 1
        raise AssertionError(f"op {op} not allowed")
    prod = run(f)
    # R2: per cell noun in f tree, positions * [decoded] == decode events
    pos = {}
    st = [f]
    while st:
        n = st.pop()
        if isinstance(n, tuple):
            pos[n] = pos.get(n, 0) + 1
            st.append(n[0]); st.append(n[1])
    dn = {}
    for (n, _, _), c in decodes.items():
        dn[n] = dn.get(n, 0) + c
    for n, d in dn.items():
        assert pos.get(n, 0) == d, f"R2: pos={pos.get(n,0)} dec={d} for {str(n)[:80]}"
    return prod, evals[0]

# ---------------- runner ----------------

def pad2(n):
    p = 1
    while p < n: p *= 2
    return p

def run_roswell(name, s, f, ver=2, timeout=3600):
    blob = jam((ver, (s, f)))
    open(name + ".jam", "wb").write(blob)
    t0 = time.time()
    r = subprocess.run(["/usr/bin/time", "-l", ROSWELL, "compute", "--nock", name + ".jam"],
                       capture_output=True, text=True, timeout=timeout)
    wall = time.time() - t0
    log = re.sub(r'\x1b\[[0-9;]*m', '', r.stdout + r.stderr)
    times = re.findall(r'took: ([0-9.]+m?s)', log)
    ok = re.search(r'zkml-verified[\x00\s]+%\.y', log) is not None
    size = re.findall(r'proof-size-bytes[\x00\s]+([0-9.]+)', log)
    rss = re.findall(r'(\d+)\s+maximum resident set size', log)
    hts = None
    try:
        p = cue(open("zkml-proof.jam", "rb").read())
        tag = int.from_bytes(b'heights', 'little')
        stck = [p]
        while stck:
            xx = stck.pop()
            if isinstance(xx, tuple):
                if xx[0] == tag:
                    l, hts = xx[1], []
                    while l != 0: hts.append(l[0]); l = l[1]
                else: stck.extend(xx)
    except Exception:
        pass
    return dict(verified=ok, wall=round(wall, 1), times=times,
                proof_b=size[0] if size else None, heights=hts,
                rss_gb=round(int(rss[0]) / 2**30, 2) if rss else None,
                jam_b=len(blob))

# ---------------- nets ----------------

def xor_layers():
    return [([[1, 1], [1, 1]], [1, 2]),
            ([[1, -1]], [1])]

def rand_net(n_in, sizes, seed=7):
    rng = random.Random(seed)
    layers = []
    prev = n_in
    for sz in sizes:
        W = [[rng.choice((-1, 1)) for _ in range(prev)] for _ in range(sz)]
        T = [prev // 2 for _ in range(sz)]
        layers.append((W, T))
        prev = sz
    return layers

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "xor"
    if mode == "xor":
        for x1 in (0, 1):
            for x2 in (0, 1):
                s, f, st = build_net([x1, x2], xor_layers(), k_group=2)
                prod, ev = check_and_eval(s, f)
                y = prod[1]
                assert y == (x1 ^ x2), f"model wrong: {prod}"
                mh, ch = pad2(st['mem'] + 1), pad2(ev + 1)
                print(f"x=({x1},{x2}) y={y} slots={st['nslots']} checks={st['nchecks']}"
                      f" memcells={st['mem']} evals={ev} -> heights [{mh},{ch}]")
                r = run_roswell(f"nn3-xor-{x1}{x2}", s, f)
                print("   ", r)
    elif mode == "stats":
        # predicted sizes for a ladder of nets, no proving
        for n_in, sizes in [(16, [4]), (64, [8]), (256, [16, 10]),
                            (784, [16, 10]), (784, [32, 10])]:
            x = [random.Random(1).randint(0, 1) for _ in range(n_in)]
            s, f, st = build_net(x, rand_net(n_in, sizes), k_group=3)
            prod, ev = check_and_eval(s, f)
            mh, ch = pad2(st['mem'] + 1), pad2(ev + 1)
            macs = sum(a * b for a, b in zip([n_in] + sizes, sizes))
            print(f"{n_in}->{sizes}: MACs={macs} slots={st['nslots']} checks={st['nchecks']}"
                  f" memcells={st['mem']} evals={ev} heights [{mh},{ch}]"
                  f" est_prove={0.02*mh:.0f}s cells/MAC={st['mem']/macs:.1f}")
    elif mode == "pack":
        # packing demo: 64->8 alone vs 64->8 + four XOR inferences,
        # identical trace heights => extra inferences are free
        r = random.Random(2)
        x1 = [r.randint(0, 1) for _ in range(64)]
        n1 = rand_net(64, [8], seed=3)
        xors = [([a, b], xor_layers()) for a in (0, 1) for b in (0, 1)]
        for name, nets in [("pack-single", [(x1, n1)]),
                           ("pack-plus4xor", [(x1, n1)] + xors)]:
            s, f, st = build_multi(nets, 3)
            prod, ev = check_and_eval(s, f)
            assert prod[0] == 0
            print(f"{name}: mem={st['mem']} evals={ev} "
                  f"heights [{pad2(st['mem']+1)},{pad2(ev+1)}] outs={st['outputs']}")
            print("  ", run_roswell(name, s, f, timeout=3600))
    elif mode == "net":
        n_in = int(sys.argv[2]); sizes = [int(v) for v in sys.argv[3:]] or [4]
        x = [random.Random(1).randint(0, 1) for _ in range(n_in)]
        s, f, st = build_net(x, rand_net(n_in, sizes), k_group=3)
        prod, ev = check_and_eval(s, f)
        assert prod[0] == 0, "grand check failed"
        mh, ch = pad2(st['mem'] + 1), pad2(ev + 1)
        print(f"{n_in}->{sizes}: memcells={st['mem']} evals={ev} -> heights [{mh},{ch}]"
              f" outputs={st['outputs']}")
        r = run_roswell(f"nn3-{n_in}-{'-'.join(map(str,sizes))}", s, f,
                        timeout=int(os.environ.get('TMO', 3600)))
        print(r)
