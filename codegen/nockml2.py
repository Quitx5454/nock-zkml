#!/usr/bin/env python3
"""
zkML-on-Nock v3: XOR MLP as Nock that satisfies the zkVM table invariants.

Empirically derived rules for a computation the nockchain STARK verifier
accepts (tables v0/v1/v2 as shipped):
  R1. opcode 0 with axis!=1 may only slot into the BOOT subject
      (memory table's op0 multiset only covers the boot [s f] trees).
  R2. for every cell noun n in the formula tree:
        #positions(n) * [n was ever decoded] == #decode-events(n)
      (memory table credits per position with a 0/1 flag; compute table
      counts actual decode events). Sufficient discipline: all formula
      cells globally unique, each evaluated at most once.
  R3. loop-free (re-evaluating a formula noun breaks R2).

Consequences: no subject-threaded recursion; inputs are replicated in the
boot subject so every read site uses a distinct axis; constants are
generated from per-site salted seeds so no [1 v] noun repeats.
"""
import sys
from nockml import cell, jam, cue, nock
import nockml

# ---------------- unique-noun codegen ----------------

class Gen:
    def __init__(self, subject):
        self.used = set()
        self.salt = 1000        # salt atoms; disjoint from data values
        self._collect(subject)  # avoid colliding with subject subtrees

    def _collect(self, n):
        if isinstance(n, tuple):
            self.used.add(n)
            self._collect(n[0]); self._collect(n[1])

    def _reg(self, n):
        assert n not in self.used, f"noun reuse: {n}"
        self.used.add(n)
        return n

    def _reg_tree(self, n):
        """register every cell of a freshly built noun"""
        if isinstance(n, tuple):
            self._reg(n)
            # children already registered when built bottom-up
        return n

    def fresh_salt(self):
        self.salt += 2          # K uses both s and s+1
        return self.salt

    def K(self, v):
        """constant v as a unique-noun formula:
           0 = (5 [1 s+1] [4 [1 s]])  (s+1 == s+1 -> yes -> 0), then v x op4"""
        s = self.fresh_salt()
        a = self._reg((1, s))
        b = self._reg((4, a))
        c = self._reg((1, s + 1))
        pair = self._reg((c, b))
        f = self._reg((5, pair))
        for _ in range(v):
            f = self._reg((4, f))
        return f

    def AX(self, axis):
        return self._reg((0, axis))

    def INC(self, f):
        return self._reg((4, f))

    def EQ(self, a, b):
        pair = self._reg((a, b))
        return self._reg((5, pair))

    def IF(self, t, y, n):
        yn = self._reg((y, n))
        tyn = self._reg((t, yn))
        return self._reg((6, tyn))

    def CONS(self, a, b):
        return self._reg((a, b))

# ---------------- static checker: emulate fock's decode/zero recording ----------------

def check(s, f):
    decodes = {}   # noun triple -> count
    zeroes = []    # (subject, axis)
    def dec(k):
        decodes[k] = decodes.get(k, 0) + 1
    def run(subj, form):
        assert isinstance(form, tuple), "atom formula"
        op = form[0]
        if isinstance(op, tuple):
            dec((form, form[0], form[1]))
            return (run(subj, form[0]), run(subj, form[1]))
        arg = form[1]
        if op == 0:
            dec((form, 0, arg)); zeroes.append((subj, arg))
            return nockml.slot(arg, subj)
        if op == 1:
            dec((form, 1, arg)); return arg
        if op == 3:
            dec((form, 3, arg)); r = run(subj, arg)
            return 0 if isinstance(r, tuple) else 1
        if op == 4:
            dec((form, 4, arg)); return run(subj, arg) + 1
        if op == 5:
            dec((form, 5, arg)); dec((arg, arg[0], arg[1]))
            return 0 if run(subj, arg[0]) == run(subj, arg[1]) else 1
        if op == 6:
            t, yn = arg[0], arg[1]
            dec((form, 6, arg)); dec((arg, t, yn)); dec((yn, yn[0], yn[1]))
            tv = run(subj, t)
            assert tv in (0, 1)
            return run(subj, yn[0] if tv == 0 else yn[1])
        raise AssertionError(f"op {op} not in disciplined subset")
    prod = run(s, f)

    # R1: all op0 axis!=1 against boot subject
    for subj, ax in zeroes:
        assert ax == 1 or subj is s or subj == s, f"op0 on non-boot subject"

    # R2: per-position flag credit == decode count, over the f tree
    pos = {}
    def walk(n):
        if isinstance(n, tuple):
            pos[n] = pos.get(n, 0) + 1
            walk(n[0]); walk(n[1])
    walk(f)
    decoded_nouns = {}
    for (n, _, _), c in decodes.items():
        decoded_nouns[n] = decoded_nouns.get(n, 0) + c
    for n, d in decoded_nouns.items():
        p = pos.get(n, 0)
        assert p == d, f"R2 violated: {n} positions={p} decodes={d}"
    for n, p in pos.items():
        if n in decoded_nouns:
            continue  # handled above
        # never decoded: flag 0, fine
    return prod

# ---------------- the model ----------------
# quantized MLP 2-2-1, step activations, XOR; weights [[1 1],[1 1]] and
# thresholds t1=1, t2=2 on the hidden layer; output = h1 AND NOT h2.
# Every input read gets a private slot in the boot subject (right-nested
# list; item j sits at axis 2^(j+2)-2), so no [0 axis] noun ever repeats.

class Reader:
    def __init__(self):
        self.vals = []
    def alloc(self, v):
        """reserve a subject slot holding v; return its axis"""
        j = len(self.vals)
        self.vals.append(v)
        return (1 << (j + 2)) - 2
    def subject(self):
        s = 0
        for v in reversed(self.vals):
            s = (v, s)
        return s

def build(x1, x2):
    rd = Reader()
    # pre-draft subject slots; codegen wires one axis per read site
    g = Gen(0)                      # register subject cells afterwards
    def X(v):
        return g.AX(rd.alloc(v))
    # neuron 1 (OR): sum1 = x1+x2, h1 = [sum1 >= 1]
    sum1 = g.IF(g.EQ(X(x1), g.K(0)), X(x2), g.INC(X(x2)))
    h1 = g.IF(g.EQ(sum1, g.K(0)), g.K(0), g.K(1))
    # neuron 2 (AND): sum2 = x1+x2, h2 = [sum2 >= 2]
    sum2 = g.IF(g.EQ(X(x1), g.K(0)), X(x2), g.INC(X(x2)))
    h2 = g.IF(g.EQ(sum2, g.K(2)), g.K(1), g.K(0))
    # output neuron: y = [h1 - h2 >= 1] = h1 AND NOT h2  (XOR)
    y = g.IF(g.EQ(h1, g.K(1)),
             g.IF(g.EQ(h2, g.K(0)), g.K(1), g.K(0)),
             g.K(0))
    # second head: recompute the pre-activation sum (dot product) as a
    # public output alongside the classification
    sum3 = g.IF(g.EQ(X(x1), g.K(0)), X(x2), g.INC(X(x2)))
    f = g.CONS(y, sum3)
    s = rd.subject()
    # safety: no subject cell may equal a formula cell
    def cells(n, acc):
        if isinstance(n, tuple):
            acc.add(n); cells(n[0], acc); cells(n[1], acc)
        return acc
    assert not (cells(s, set()) & cells(f, set())), "subject/formula noun collision"
    return s, f

if __name__ == "__main__":
    ver = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    print("== disciplined XOR MLP (unique-noun form) ==")
    for x1 in (0, 1):
        for x2 in (0, 1):
            s, f = build(x1, x2)
            prod = check(s, f)              # table-invariant checker
            nockml.STEPS = 0
            y = nock(s, f)                  # reference interpreter
            assert y == prod
            assert y[0] == x1 ^ x2, f"model wrong: {y}"
            noun = (ver, (s, f))
            blob = jam(noun)
            assert cue(blob) == noun
            name = f"mlp-{x1}{x2}.jam"
            open(name, "wb").write(blob)
            print(f"  x=({x1},{x2}) -> y={y[0]} (dot={y[1]}) steps={nockml.STEPS}"
                  f"  invariants OK -> {name} ({len(blob)}B)")
