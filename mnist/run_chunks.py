#!/usr/bin/env python3
"""
Resumable logging runner for the 17 MNIST chunks.

For each chunk (in order): jam [ver [s f]], run `roswell compute --nock`, parse
the on-chain product (valid-flag + outputs), STARK verified flag, proof size,
trace heights, peak RSS, prove/verify times.  Copies each proof to proofs/ and
appends one JSON line to results.jsonl.  Already-done chunks are skipped, so a
disconnect/restart resumes where it left off.

Usage:
  python3 run_chunks.py            # run all not-yet-done chunks
  python3 run_chunks.py L1-n00     # run just one chunk (by name)
"""
import sys, os, re, json, time, shutil, subprocess
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import nockml3 as N
from mnist_circuits import build_all

ROSWELL = N.ROSWELL
CIRC = f"{HERE}/circuits"; PROOFS = f"{HERE}/proofs"; LOGS = f"{HERE}/logs"
for d in (CIRC, PROOFS, LOGS): os.makedirs(d, exist_ok=True)
RESULTS = f"{HERE}/results.jsonl"

def strip_ansi(t): return re.sub(r'\x1b\[[0-9;]*m', '', t)

def parse_product(log):
    """return (flag, ints) where ints are all atoms in the product noun in
       printed order (flag first). Product printed as [ %zkml-product <noun> ]."""
    i = log.find('%zkml-product')
    if i < 0: return None, None
    s = log[i + len('%zkml-product'):]
    j = s.find('[')
    if j < 0: return None, None
    depth, k = 0, j
    while k < len(s):
        if s[k] == '[': depth += 1
        elif s[k] == ']':
            depth -= 1
            if depth == 0: break
        k += 1
    noun = s[j:k + 1]
    nums = [int(m) for m in re.findall(r'\d+', noun)]
    if not nums: return None, None
    return nums[0], nums

def run_one(chunk, timeout=5400):
    name = chunk["name"]; ver = chunk["ver"]; s, f = chunk["s"], chunk["f"]
    jampath = f"{CIRC}/{name}.jam"
    open(jampath, "wb").write(N.jam((ver, (s, f))))
    logpath = f"{LOGS}/{name}.log"
    t0 = time.time()
    r = subprocess.run(["/usr/bin/time", "-l", ROSWELL, "compute", "--nock", jampath],
                       capture_output=True, text=True, timeout=timeout)
    wall = time.time() - t0
    log = strip_ansi(r.stdout + r.stderr)
    open(logpath, "w").write(log)
    flag, prod_ints = parse_product(log)
    verified = re.search(r'zkml-verified\W+%\.y', log) is not None
    times = re.findall(r'took:\s*([0-9.]+)\s*(m?s)', log)
    def to_s(v, u): return float(v) / 1000 if u == 'ms' else float(v)
    tsec = [round(to_s(v, u), 3) for v, u in times]
    size_kb = re.findall(r'zkml-proof-size-bytes\W+([0-9.]+)', log)
    rss = re.findall(r'(\d+)\s+maximum resident set size', log)
    # heights from the emitted proof
    hts = None
    proofpath = None
    if os.path.exists("zkml-proof.jam"):
        try:
            p = N.cue(open("zkml-proof.jam", "rb").read())
            tag = int.from_bytes(b'heights', 'little')
            stk = [p]
            while stk:
                xx = stk.pop()
                if isinstance(xx, tuple):
                    if xx[0] == tag:
                        l, hts = xx[1], []
                        while l != 0: hts.append(l[0]); l = l[1]
                    else: stk.extend(xx)
        except Exception: pass
        proofpath = f"{PROOFS}/{name}.proof.jam"
        shutil.copy("zkml-proof.jam", proofpath)
    proof_bytes = os.path.getsize(proofpath) if proofpath else None
    out = dict(
        name=name, kind=chunk["kind"], ver=ver,
        verified=verified, flag=flag,
        expect_flag=chunk["expect_flag"], expect_out=chunk["expect_out"],
        product_ints=prod_ints,
        heights=hts, proof_bytes=proof_bytes,
        proof_kb=float(size_kb[0]) if size_kb else None,
        rss_gb=round(int(rss[0]) / 2**30, 2) if rss else None,
        prove_s=tsec[0] if len(tsec) > 0 else None,
        verify_s=tsec[1] if len(tsec) > 1 else None,
        wall_s=round(wall, 1),
        exit=r.returncode, jam_bytes=os.path.getsize(jampath),
        proof=proofpath)
    return out

def done_names():
    if not os.path.exists(RESULTS): return set()
    return {json.loads(l)["name"] for l in open(RESULTS) if l.strip()}

def main():
    chunks, meta = build_all()
    only = sys.argv[1] if len(sys.argv) > 1 else None
    done = done_names()
    for c in chunks:
        if only and c["name"] != only: continue
        if c["name"] in done and not only:
            print(f"[skip] {c['name']} (done)"); continue
        print(f"[run ] {c['name']} heights~{c['heights']} ...", flush=True)
        res = run_one(c)
        ok = (res["verified"] and res["flag"] == 0)
        with open(RESULTS, "a") as fp:
            fp.write(json.dumps(res) + "\n")
        print(f"[done] {c['name']} verified={res['verified']} flag={res['flag']} "
              f"heights={res['heights']} prove={res['prove_s']}s verify={res['verify_s']}s "
              f"size={res['proof_bytes']}B rss={res['rss_gb']}GB wall={res['wall_s']}s "
              f"{'OK' if ok else 'CHECK!'}", flush=True)

if __name__ == "__main__":
    main()
