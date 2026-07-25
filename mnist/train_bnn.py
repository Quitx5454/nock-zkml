#!/usr/bin/env python3
"""
Train a binarized 784-16-10 MLP on MNIST with a straight-through estimator.

Deployment (== what the Nock circuit computes) is pure integer:
    a1 = W1b @ x                 # x in {0,1}^784, W1b in {+-1}^(16x784)
    h  = (a1 >= theta1)          # 1-bit activation, integer per-neuron threshold
    a2 = W2b @ h                 # W2b in {+-1}^(10x16)
    score = a2 + beta2           # integer output bias
    pred  = argmax(score)

Training uses binarized weights in the forward pass (STE updates real shadow
weights), and a BatchNorm-with-gamma=1 on the hidden pre-activation so the
STE gradient is well scaled.  At the end the BN is folded into the integer
per-neuron threshold theta1 = round(mu - beta1*sigma), and the output BN/bias
into integer beta2.  The reported accuracy is the DEPLOYED integer model's
test accuracy -- the exact function the circuit + public post-processing runs.
"""
import numpy as np, struct, os, json

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
rng = np.random.default_rng(0)

def load_idx(path):
    with open(path, "rb") as fp:
        magic, = struct.unpack(">I", fp.read(4))
        if magic == 2051:
            n, r, c = struct.unpack(">III", fp.read(12))
            return np.frombuffer(fp.read(), np.uint8).reshape(n, r * c)
        elif magic == 2049:
            n, = struct.unpack(">I", fp.read(4))
            return np.frombuffer(fp.read(), np.uint8)
        raise ValueError(magic)

Xall = (load_idx(f"{DATA}/train-images-idx3-ubyte") > 127).astype(np.float32)  # binarize pixels
Yall = load_idx(f"{DATA}/train-labels-idx1-ubyte").astype(np.int64)
Xte = (load_idx(f"{DATA}/t10k-images-idx3-ubyte") > 127).astype(np.float32)
Yte = load_idx(f"{DATA}/t10k-labels-idx1-ubyte").astype(np.int64)
# hold out 5k of train as validation for honest model selection
vperm = rng.permutation(Xall.shape[0]); vi = vperm[:5000]; ti = vperm[5000:]
Xtr, Ytr = Xall[ti], Yall[ti]
Xval, Yval = Xall[vi], Yall[vi]
print(f"train {Xtr.shape} val {Xval.shape} test {Xte.shape}  pixels binarized at >127")

N_IN, N_HID, N_OUT = 784, 16, 10
def sign(w): return np.where(w >= 0, 1.0, -1.0)

# real shadow weights
W1r = rng.normal(0, 1/np.sqrt(N_IN), (N_HID, N_IN)).astype(np.float32)
W2r = rng.normal(0, 1/np.sqrt(N_HID), (N_OUT, N_HID)).astype(np.float32)
beta1 = np.zeros(N_HID, np.float32)          # hidden BN shift (gamma fixed = 1)
beta2 = np.zeros(N_OUT, np.float32)          # output bias
# running BN stats for the hidden pre-activation
run_mu  = np.zeros(N_HID, np.float32)
run_var = np.ones(N_HID, np.float32)
mom, eps = 0.9, 1e-4

# Adam state
def zeros_like(*a): return [np.zeros_like(x) for x in a]
mW1, vW1, mW2, vW2, mb1, vb1, mb2, vb2 = zeros_like(W1r, W1r, W2r, W2r, beta1, beta1, beta2, beta2)
b1a=b2a=0
lr, beta_a, beta_b = 2e-3, 0.9, 0.999
t_adam = 0

def adam(p, g, m, v):
    global t_adam
    m[:] = beta_a*m + (1-beta_a)*g
    v[:] = beta_b*v + (1-beta_b)*(g*g)
    mh = m/(1-beta_a**t_adam); vh = v/(1-beta_b**t_adam)
    p -= lr*mh/(np.sqrt(vh)+1e-8)

EPOCHS, BS = 40, 128
lr0 = lr
ntr = Xtr.shape[0]
best = dict(val=-1)
for ep in range(EPOCHS):
    lr = lr0 * 0.5 * (1 + np.cos(np.pi * ep / EPOCHS))   # cosine decay
    perm = rng.permutation(ntr)
    for i in range(0, ntr, BS):
        idx = perm[i:i+BS]; x = Xtr[idx]; y = Ytr[idx]; B = x.shape[0]
        t_adam += 1
        W1b, W2b = sign(W1r), sign(W2r)
        a1 = x @ W1b.T                                   # (B,16)
        mu = a1.mean(0); var = a1.var(0)
        run_mu[:]  = mom*run_mu + (1-mom)*mu
        run_var[:] = mom*run_var + (1-mom)*var
        a1n = (a1 - mu)/np.sqrt(var+eps) + beta1          # gamma = 1
        h = (a1n >= 0).astype(np.float32)                 # {0,1} step
        a2 = h @ W2b.T + beta2                            # (B,10)
        # softmax CE
        z = a2 - a2.max(1, keepdims=True); ez = np.exp(z); p = ez/ez.sum(1, keepdims=True)
        onehot = np.zeros_like(p); onehot[np.arange(B), y] = 1
        dl = (p - onehot)/B                               # (B,10)
        # output grads
        gW2 = dl.T @ h; gb2 = dl.sum(0)
        dh = dl @ W2b                                     # (B,16)
        # STE through step: grad passes where |a1n|<1
        da1n = dh * (np.abs(a1n) < 1)
        gb1 = da1n.sum(0)
        da1 = da1n / np.sqrt(var+eps)                     # through BN (approx, ignore mu/var deriv)
        gW1 = da1.T @ x
        # STE weight update: shadow weights, clip to [-1,1]
        adam(W1r, gW1, mW1, vW1); adam(W2r, gW2, mW2, vW2)
        adam(beta1, gb1, mb1, vb1); adam(beta2, gb2, mb2, vb2)
        np.clip(W1r, -1, 1, out=W1r); np.clip(W2r, -1, 1, out=W2r)

    # ---- deployed integer model eval each epoch (val for selection) ----
    W1b, W2b = sign(W1r).astype(np.int32), sign(W2r).astype(np.int32)
    sigma = np.sqrt(run_var + eps)
    theta1 = np.round(run_mu - beta1*sigma).astype(np.int32)
    bias2  = np.round(beta2).astype(np.int32)
    def eval_int(X, Y):
        a1 = X.astype(np.int32) @ W1b.T
        h = (a1 >= theta1).astype(np.int32)
        score = h @ W2b.T + bias2
        return (score.argmax(1) == Y).mean()
    tr_acc = eval_int(Xtr, Ytr); va_acc = eval_int(Xval, Yval); te_acc = eval_int(Xte, Yte)
    print(f"epoch {ep+1:2d}  int-model train={tr_acc:.4f} val={va_acc:.4f} test={te_acc:.4f}  "
          f"theta1[min,max]=[{theta1.min()},{theta1.max()}]")
    if va_acc > best['val']:
        best = dict(val=va_acc, ep=ep+1,
                    W1b=W1b.copy(), W2b=W2b.copy(),
                    theta1=theta1.copy(), bias2=bias2.copy())

# ---- finalize: use best-on-validation snapshot ----
print(f"\nselected epoch {best['ep']} (val={best['val']:.4f})")
W1b, W2b = best['W1b'], best['W2b']
theta1, bias2 = best['theta1'], best['bias2']

# clamp theta1 into the range the threshold circuit can encode: with
# t = theta+nn required in [0, 1024] (m=10, n_max=784), nn = #neg weights/row.
nn1 = (W1b < 0).sum(1)                    # per hidden neuron
lo = -nn1                                 # theta >= -nn  -> t >= 0
hi = 1024 - nn1                           # theta <= 1024-nn -> t <= 1024
theta1c = np.clip(theta1, lo, hi).astype(np.int32)
if not np.array_equal(theta1, theta1c):
    print("clamped theta1 on neurons:", np.where(theta1 != theta1c)[0].tolist())
theta1 = theta1c

def eval_int(X, Y):
    a1 = X.astype(np.int32) @ W1b.T
    h = (a1 >= theta1).astype(np.int32)
    score = h @ W2b.T + bias2
    return (score.argmax(1) == Y).mean(), score.argmax(1)

tr_acc, _ = eval_int(Xtr, Ytr)
te_acc, te_pred = eval_int(Xte, Yte)
print(f"\nFINAL deployed integer model:  train={tr_acc:.4f}  test={te_acc:.4f}")

# save weights
np.savez(f"{HERE}/bnn_weights.npz",
         W1=W1b, theta1=theta1, W2=W2b, beta2=bias2)
meta = dict(n_in=N_IN, n_hid=N_HID, n_out=N_OUT,
            train_acc=float(tr_acc), test_acc=float(te_acc),
            epochs=EPOCHS, batch=BS,
            theta1=theta1.tolist(), beta2=bias2.tolist(),
            nn1=nn1.tolist(), nn2=(W2b < 0).sum(1).tolist())
json.dump(meta, open(f"{HERE}/bnn_meta.json", "w"), indent=1)

# pick a handful of correctly-classified test digits across several classes
correct = np.where(te_pred == Yte)[0]
chosen = {}
for i in correct:
    c = int(Yte[i])
    if c not in chosen:
        chosen[c] = int(i)
    if len(chosen) >= 8:
        break
digits = {str(c): dict(index=i, label=c,
                       x=Xte[i].astype(np.int32).tolist(),
                       pred=int(te_pred[i]))
          for c, i in sorted(chosen.items())}
json.dump(digits, open(f"{HERE}/test_digits.json", "w"))
print("saved test digits for classes:", sorted(chosen.keys()))
print("weights -> bnn_weights.npz  meta -> bnn_meta.json  digits -> test_digits.json")
