#!/usr/bin/env python3
"""
zkML-on-Nock PoC: build a tiny quantized MLP (2-2-1, step activation, XOR)
as a raw Nock [subject formula] using ONLY opcodes 0-8 (the subset supported
by nockchain's fock/fink zkVM interpreter -- opcodes 9/10/11 crash there).

Arithmetic is genuine: add/mul/gte are recursive Nock loops via opcode 2
(the classic "formula in the subject" trick), i.e. the same formulas work
for any small naturals, not just booleans.

Outputs: <name>.jam files containing jam([subject formula]) for
`roswell compute <file>.jam` (forked kernel proves + verifies them).
"""
import sys

# ---------- noun model: int = atom, tuple(a, b) = cell ----------

def cell(*xs):
    """right-nest [a b c ...] like hoon"""
    if len(xs) == 1:
        return xs[0]
    return (xs[0], cell(*xs[1:]))

# ---------- reference Nock interpreter, opcodes 0-8 only ----------
# mirrors hoon/common/ztd/eight.hoon ++interpret (fock), incl. loobean check on 6

class NockError(Exception):
    pass

STEPS = 0  # counts formula-node evaluations ~ compute-table rows

def frag(axis, noun):
    if axis == 0:
        raise NockError("axis 0")
    while axis != 1:
        if not isinstance(noun, tuple):
            raise NockError("frag into atom")
        noun = noun[0] if (axis >> (axis.bit_length() - 2)) & 1 == 0 else noun[1]
        # strip the top bit below MSB: standard cap/mas
        axis = (axis & ((1 << (axis.bit_length() - 2)) - 1)) | (1 << (axis.bit_length() - 2))
        axis = axis & ~(1 << (axis.bit_length() - 1)) if False else axis
        # simpler: recompute below
        break
    else:
        return noun
    # cleaner implementation:
    return noun if axis == 1 else None

def slot(axis, noun):
    if axis == 0:
        raise NockError("axis 0")
    bits = bin(axis)[3:]  # drop '0b1'
    for b in bits:
        if not isinstance(noun, tuple):
            raise NockError("slot into atom")
        noun = noun[0] if b == '0' else noun[1]
    return noun

def nock(s, f):
    global STEPS
    STEPS += 1
    if not isinstance(f, tuple):
        raise NockError("atom formula")
    op = f[0]
    if isinstance(op, tuple):  # autocons
        return (nock(s, op if isinstance(op, tuple) else op) if False else nock(s, f[0]),
                nock(s, f[1]))
    arg = f[1]
    if op == 0:
        return slot(arg, s)
    if op == 1:
        return arg
    if op == 2:
        s2 = nock(s, arg[0])
        f2 = nock(s, arg[1])
        return nock(s2, f2)
    if op == 3:
        return 0 if isinstance(nock(s, arg), tuple) else 1
    if op == 4:
        r = nock(s, arg)
        if isinstance(r, tuple):
            raise NockError("increment cell")
        return r + 1
    if op == 5:
        a = nock(s, arg[0])
        b = nock(s, arg[1])
        return 0 if a == b else 1
    if op == 6:
        t = nock(s, arg[0])
        if t not in (0, 1):
            raise NockError("6 test not loobean")  # fock: ?> ?=(? p.test)
        branch = arg[1][0] if t == 0 else arg[1][1]
        return nock(s, branch)
    if op == 7:
        return nock(nock(s, arg[0]), arg[1])
    if op == 8:
        return nock((nock(s, arg[0]), s), arg[1])
    raise NockError(f"opcode {op} unsupported by fock (only 0-8)")

# ---------- recursive-arithmetic combinators (loop subject = [state F]) ----------
# state axes when state=[i a b]: i=4  a=10  b=11 ; loop formula F at axis 3

# F_add: state [i acc b]; if i==b -> acc else recurse [i+1 acc+1 b]
F_ADD = cell(6, (cell(5, cell(0, 4), cell(0, 11))),
             cell(0, 10),
             cell(2,
                  ((((4, (0, 4)), ((4, (0, 10)), (0, 11))), (0, 3))),
                  cell(0, 3)))

# F_gte: state [i a b]; if i==b -> 1 (a>=b) elif i==a -> 0 else recurse [i+1 a b]
F_GTE = cell(6, cell(5, cell(0, 4), cell(0, 11)),
             cell(1, 1),
             cell(6, cell(5, cell(0, 4), cell(0, 10)),
                  cell(1, 0),
                  cell(2,
                       (((4, (0, 4)), (0, 5)), (0, 3)),
                       cell(0, 3))))

def call2(F, fa, fb):
    """invoke loop core F with init state [0 a b] built from formulas fa, fb"""
    init_subj = (((1, 0), (fa, fb)), (1, F))   # autocons -> [[0 a b] F]
    return cell(2, init_subj, cell(1, F))

def ADD(fa, fb):
    return call2(F_ADD, fa, fb)

def GTE(fa, fb):
    return call2(F_GTE, fa, fb)

# F_mul: state [j acc a b] (j=4 acc=10 a=22 b=23); if j==b -> acc
#        else recurse [j+1 add(acc,a) a b]
_inner_add = cell(2, (((1, 0), ((0, 10), (0, 22))), (1, F_ADD)), cell(1, F_ADD))
F_MUL = cell(6, cell(5, cell(0, 4), cell(0, 23)),
             cell(0, 10),
             cell(2,
                  ((((4, (0, 4)), (_inner_add, ((0, 22), (0, 23)))), (0, 3))),
                  cell(0, 3)))

def MUL(fa, fb):
    init_subj = (((1, 0), ((1, 0), (fa, fb))), (1, F_MUL))  # [0 0 a b]
    return cell(2, init_subj, cell(1, F_MUL))

# ---------- the model: quantized MLP 2-2-1 computing XOR ----------
# subject: [x1 x2]           x1 = axis 2, x2 = axis 3
# layer 1 (2 neurons, shared weights w=[2 2], thresholds t1=2 t2=4):
#   dot = 2*x1 + 2*x2        (real mul/add loops)
#   h1  = step(dot - t1) = gte(dot, 2)     ("OR" neuron)
#   h2  = step(dot - t2) = gte(dot, 4)     ("AND" neuron)
# layer 2 (1 neuron, w=[1 -1], threshold 1):
#   y   = step(h1 - h2 - 0) = gte(h1, h2+1)  -> XOR(x1, x2)

W11 = W12 = 2
T1, T2 = 2, 4

def build_formula():
    f_dot = ADD(MUL((1, W11), (0, 2)), MUL((1, W12), (0, 3)))
    # 8: push dot -> subject [dot x1 x2]; dot=2 x1=6 x2=7
    f_h1 = GTE((0, 2), (1, T1))
    f_h2 = GTE((0, 2), (1, T2))
    # 8: push [h1 h2] -> subject [[h1 h2] dot x1 x2]; h1=4 h2=5
    f_out = GTE((0, 4), (4, (0, 5)))          # h1 >= h2+1
    return cell(8, f_dot, cell(8, (f_h1, f_h2), f_out))

# ---------- jam (urbit noun serialization), no backrefs ----------

class BitWriter:
    def __init__(self):
        self.bits = []
    def bit(self, b):
        self.bits.append(b)
    def num(self, n, width):
        for i in range(width):
            self.bits.append((n >> i) & 1)
    def mat(self, n):
        if n == 0:
            self.bit(1)
            return
        blen = n.bit_length()
        mlen = blen.bit_length()
        self.num(0, mlen)          # mlen zeros
        self.bit(1)
        self.num(blen & ((1 << (mlen - 1)) - 1), mlen - 1)  # blen sans top bit
        self.num(n, blen)
    def bytes(self):
        out = bytearray((len(self.bits) + 7) // 8)
        for i, b in enumerate(self.bits):
            if b:
                out[i // 8] |= 1 << (i % 8)
        return bytes(out)

def jam(noun):
    w = BitWriter()
    def go(n):
        if isinstance(n, tuple):
            w.bit(1); w.bit(0)     # cell tag "01" (lsb first: 1 then 0)
            go(n[0]); go(n[1])
        else:
            w.bit(0)               # atom tag
            w.mat(n)
    go(noun)
    return w.bytes()

def cue(data):
    """reference cue incl. backrefs, to self-check jam"""
    pos = 0
    def rbit():
        nonlocal pos
        b = (data[pos // 8] >> (pos % 8)) & 1
        pos += 1
        return b
    def rub():
        nonlocal pos
        z = 0
        while rbit() == 0:
            z += 1
        if z == 0:
            return 0
        blen = 1 << (z - 1)
        low = 0
        for i in range(z - 1):
            low |= rbit() << i
        blen = blen | low
        val = 0
        for i in range(blen):
            val |= rbit() << i
        return val
    refs = {}
    def go():
        nonlocal pos
        start = pos
        if rbit() == 0:
            v = rub()
        else:
            if rbit() == 0:
                h = go(); t = go()
                v = (h, t)
            else:
                v = refs[rub()]
        refs[start] = v
        return v
    return go()

# ---------- main ----------

def run_case(x1, x2):
    global STEPS
    s = (x1, x2)
    f = build_formula()
    STEPS = 0
    y = nock(s, f)
    return y, STEPS

if __name__ == "__main__":
    f = build_formula()
    print("== XOR MLP truth table (reference fock-subset interpreter) ==")
    ok = True
    for x1 in (0, 1):
        for x2 in (0, 1):
            y, steps = run_case(x1, x2)
            expect = x1 ^ x2
            ok &= (y == expect)
            print(f"  x=({x1},{x2})  y={y}  expect={expect}  nock-steps={steps}")
    if not ok:
        print("MODEL WRONG"); sys.exit(1)

    # jam round-trip self-check + emit files
    # noun layout: [version subject formula]; version 0/1 = general tables,
    # version 2 = mining-optimized tables (op0 sound only vs boot subject!)
    ver = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    for x1 in (0, 1):
        for x2 in (0, 1):
            noun = (ver, ((x1, x2), f))   # [v s f] for %compute cause
            blob = jam(noun)
            assert cue(blob) == noun, "jam/cue mismatch"
            name = f"xor-{x1}{x2}.jam"
            with open(name, "wb") as fh:
                fh.write(blob)
            print(f"wrote {name}  v{ver} ({len(blob)} bytes)")
    print("all good")
