"""AIGER reader, simulator and bounded-model-checking unroller.

Reads binary (aig) and ASCII (aag) AIGER, including AIGER 1.9 fields: bad-state
properties (B), invariant constraints (C) and latch reset values (0, 1, the latch
itself = uninitialized, or any other literal = a reset function evaluated in the
initial state). Justice and fairness properties are read and ignored (safety only).
If a file has no bad-state properties, its outputs are the properties (old style).

BMC question at bound k: is there an initial state and input sequence such that
some bad literal is 1 at some step t <= k, with every constraint 1 at steps 0..t?
SAT = a counterexample of length <= k; UNSAT = the property holds for k steps.

Only the cone of influence of the properties and constraints is unrolled.
"""

import io


class Aig(object):
    def __init__(self):
        self.maxvar = 0
        self.inputs = []        # literals
        self.latches = []       # (lit, next, reset)
        self.outputs = []
        self.bad = []
        self.constraints = []
        self.ands = []          # (lhs, rhs0, rhs1), lhs increasing for binary files
        self.name = ""

    # ---------------------------------------------------------------- reading
    @classmethod
    def read(cls, path):
        with open(path, "rb") as f:
            data = f.read()
        a = cls.parse(data)
        a.name = path
        return a

    @classmethod
    def parse(cls, data):
        a = cls()
        buf = io.BytesIO(data)

        def line():
            l = buf.readline()
            if not l:
                raise ValueError("unexpected end of AIGER file")
            return l.decode("ascii").strip()

        head = line().split()
        fmt = head[0]
        if fmt not in ("aig", "aag"):
            raise ValueError("not an AIGER file")
        nums = [int(x) for x in head[1:]] + [0] * 9
        M, I, L, O, A, B, C, J, F = nums[:9]
        a.maxvar = M
        binary = fmt == "aig"
        if binary:
            a.inputs = [2 * (i + 1) for i in range(I)]
        else:
            a.inputs = [int(line().split()[0]) for _ in range(I)]
        for j in range(L):
            parts = [int(x) for x in line().split()]
            if binary:
                lit, nxt = 2 * (I + j + 1), parts[0]
                rest = parts[1:]
            else:
                lit, nxt = parts[0], parts[1]
                rest = parts[2:]
            reset = rest[0] if rest else 0
            a.latches.append((lit, nxt, reset))
        a.outputs = [int(line().split()[0]) for _ in range(O)]
        a.bad = [int(line().split()[0]) for _ in range(B)]
        a.constraints = [int(line().split()[0]) for _ in range(C)]
        jsizes = [int(line().split()[0]) for _ in range(J)]
        for s in jsizes:
            for _ in range(s):
                line()
        for _ in range(F):
            line()
        if binary:
            for i in range(A):
                lhs = 2 * (I + L + i + 1)
                d0 = _varint(buf)
                d1 = _varint(buf)
                r0 = lhs - d0
                r1 = r0 - d1
                a.ands.append((lhs, r0, r1))
        else:
            for _ in range(A):
                lhs, r0, r1 = [int(x) for x in line().split()]
                a.ands.append((lhs, r0, r1))
        return a

    def properties(self):
        return self.bad if self.bad else self.outputs

    # ---------------------------------------------------------------- writing (tests)
    def to_aag(self):
        L = ["aag %d %d %d %d %d %d %d" % (self.maxvar, len(self.inputs), len(self.latches),
                                           len(self.outputs), len(self.ands), len(self.bad),
                                           len(self.constraints))]
        L += ["%d" % i for i in self.inputs]
        L += ["%d %d %d" % l for l in self.latches]
        L += ["%d" % o for o in self.outputs]
        L += ["%d" % b for b in self.bad]
        L += ["%d" % c for c in self.constraints]
        L += ["%d %d %d" % g for g in self.ands]
        return ("\n".join(L) + "\n").encode()

    def to_aig(self):
        """Binary AIGER; requires the standard numbering (inputs, latches, ANDs in order)."""
        I, Lc = len(self.inputs), len(self.latches)
        out = [("aig %d %d %d %d %d %d %d\n" % (self.maxvar, I, Lc, len(self.outputs), len(self.ands),
                                                 len(self.bad), len(self.constraints))).encode()]
        for (lit, nxt, rst) in self.latches:
            out.append(("%d %d\n" % (nxt, rst)).encode())
        for x in self.outputs + self.bad + self.constraints:
            out.append(("%d\n" % x).encode())
        for (lhs, r0, r1) in self.ands:
            if r0 < r1:
                r0, r1 = r1, r0
            out.append(_enc_varint(lhs - r0) + _enc_varint(r0 - r1))
        return b"".join(out)

    # ---------------------------------------------------------------- analysis
    def coi(self):
        """Variables in the cone of influence of the properties and constraints."""
        and_of = {g[0] >> 1: g for g in self.ands}
        latch_of = {l[0] >> 1: l for l in self.latches}
        seen = set()
        stack = [x >> 1 for x in self.properties() + self.constraints]
        while stack:
            v = stack.pop()
            if v == 0 or v in seen:
                continue
            seen.add(v)
            if v in and_of:
                _, r0, r1 = and_of[v]
                stack += [r0 >> 1, r1 >> 1]
            elif v in latch_of:
                lit, nxt, rst = latch_of[v]
                stack.append(nxt >> 1)
                if rst not in (0, 1, lit):
                    stack.append(rst >> 1)
        return seen

    def structure(self, coi=None):
        """Recognize XOR/XNOR and MUX (if-then-else) patterns among the AND gates.

        An AIG writes x XOR y as NOT(AND(NOT AND(x, NOT y), NOT AND(NOT x, y))) (or the
        XNOR variant), and s ? a : b as NOT(AND(NOT AND(s, a), NOT AND(NOT s, b))): a top
        AND over two negated ANDs whose literals are complementary in one position. A
        pattern whose other two literals are also complementary (b = NOT a) is an XOR;
        otherwise a MUX. Returns (n_xor, n_mux, n_and_in_cone); a pattern accounts for
        3 AND gates, so xor_frac = 3 * n_xor / n_and is the share of logic that is XOR.
        """
        and_of = {g[0] >> 1: g for g in self.ands}
        if coi is None:
            coi = self.coi()
        n_xor = n_mux = 0
        n_and = 0
        for lhs, r0, r1 in self.ands:
            if lhs >> 1 not in coi:
                continue
            n_and += 1
            if not (r0 & 1 and r1 & 1):
                continue
            g0, g1 = and_of.get(r0 >> 1), and_of.get(r1 >> 1)
            if g0 is None or g1 is None:
                continue
            a0, a1 = (g0[1], g0[2]), (g1[1], g1[2])
            found = None
            for i in (0, 1):
                for j in (0, 1):
                    if a0[i] == a1[j] ^ 1:           # complementary select
                        o0, o1 = a0[1 - i], a1[1 - j]
                        found = "xor" if o0 == o1 ^ 1 else "mux"
                        break
                if found:
                    break
            if found == "xor":
                n_xor += 1
            elif found == "mux":
                n_mux += 1
        return n_xor, n_mux, n_and

    def stats(self):
        c = self.coi()
        n_xor, n_mux, n_and = self.structure(c)
        return {
            "xor_frac": round(3.0 * n_xor / n_and, 3) if n_and else 0.0,
            "mux_frac": round(3.0 * n_mux / n_and, 3) if n_and else 0.0,
            "n_xor": n_xor, "n_mux": n_mux,
            "inputs": len(self.inputs), "latches": len(self.latches), "ands": len(self.ands),
            "bad": len(self.properties()), "constraints": len(self.constraints),
            "coi_inputs": sum(1 for x in self.inputs if x >> 1 in c),
            "coi_latches": sum(1 for l in self.latches if l[0] >> 1 in c),
            "coi_ands": sum(1 for g in self.ands if g[0] >> 1 in c),
            "uninit_latches": sum(1 for l in self.latches if l[0] >> 1 in c and l[2] == l[0]),
        }

    def _order(self):
        """AND gates in topological order (binary files are already ordered)."""
        if all(self.ands[i][0] < self.ands[i + 1][0] for i in range(len(self.ands) - 1)) and \
                all(g[1] < g[0] and g[2] < g[0] for g in self.ands):
            return self.ands
        and_of = {g[0] >> 1: g for g in self.ands}
        order, state = [], {}
        for g in self.ands:
            stack = [(g[0] >> 1, 0)]
            while stack:
                v, k = stack.pop()
                if state.get(v) == 2 or v not in and_of:
                    continue
                if k == 0:
                    if state.get(v) == 1:
                        raise ValueError("combinational cycle")
                    state[v] = 1
                    stack.append((v, 1))
                    _, r0, r1 = and_of[v]
                    stack += [(r0 >> 1, 0), (r1 >> 1, 0)]
                else:
                    state[v] = 2
                    order.append(and_of[v])
        return order

    # ---------------------------------------------------------------- simulation
    def simulate(self, inputs_per_step, init_free=None):
        """inputs_per_step[t][i] = value of input i at step t; init_free[j] = initial value
        of latch j when it is uninitialized. Returns (first bad step or None, per-step values)."""
        init_free = init_free or {}
        ands = self._order()
        lat = {}
        frames = []
        for t, xs in enumerate(inputs_per_step):
            v = {0: 0}
            for i, lit in enumerate(self.inputs):
                v[lit >> 1] = xs[i]
            if t == 0:
                for j, (lit, nxt, rst) in enumerate(self.latches):
                    if rst in (0, 1):
                        v[lit >> 1] = rst
                    elif rst == lit:
                        v[lit >> 1] = init_free.get(j, 0)
                # reset functions: evaluate in the initial state (iterate to a fixpoint)
                pending = [(j, l) for j, l in enumerate(self.latches) if l[2] not in (0, 1, l[0])]
                for j, (lit, nxt, rst) in pending:
                    v[lit >> 1] = 0
                for _ in range(len(pending) + 1):
                    self._eval(v, ands)
                    changed = False
                    for j, (lit, nxt, rst) in pending:
                        val = _val(v, rst)
                        if v[lit >> 1] != val:
                            v[lit >> 1] = val
                            changed = True
                    if not changed:
                        break
            else:
                for lit, val in lat.items():
                    v[lit >> 1] = val
            self._eval(v, ands)
            frames.append(v)
            lat = {lit: _val(v, nxt) for (lit, nxt, rst) in self.latches}
        ok = True
        for t, v in enumerate(frames):
            ok = ok and all(_val(v, c) for c in self.constraints)
            if not ok:
                return None, frames
            if any(_val(v, b) for b in self.properties()):
                return t, frames
        return None, frames

    @staticmethod
    def _eval(v, ands):
        for lhs, r0, r1 in ands:
            v[lhs >> 1] = _val(v, r0) & _val(v, r1)

    # ---------------------------------------------------------------- BMC CNF
    def bmc_cnf(self, k):
        """CNF for 'bad at some step t <= k'. Returns (n_vars, clauses, info) where
        info['input_var'][t][i] is the CNF variable of input i at step t (or None if
        outside the cone) and info['init_var'][j] that of uninitialized latch j."""
        coi = self.coi()
        ands = [g for g in self._order() if g[0] >> 1 in coi]
        latches = [(j, l) for j, l in enumerate(self.latches) if l[0] >> 1 in coi]
        n = [1]
        cls = []
        FALSE = 1
        cls.append([-FALSE])

        def new():
            n[0] += 1
            return n[0]

        def L(fr, lit):
            v = lit >> 1
            x = FALSE if v == 0 else fr[v]
            return -x if lit & 1 else x

        info = {"input_var": [], "init_var": {}}
        prev = None
        ok_prev = None
        props = []
        for t in range(k + 1):
            fr = {}
            row = []
            for lit in self.inputs:
                if lit >> 1 in coi:
                    fr[lit >> 1] = new()
                    row.append(fr[lit >> 1])
                else:
                    row.append(None)
            info["input_var"].append(row)
            if t == 0:
                for j, (lit, nxt, rst) in latches:
                    fr[lit >> 1] = new()
                for j, (lit, nxt, rst) in latches:
                    x = fr[lit >> 1]
                    if rst == 0:
                        cls.append([-x])
                    elif rst == 1:
                        cls.append([x])
                    elif rst == lit:
                        info["init_var"][j] = x
            else:
                for j, (lit, nxt, rst) in latches:
                    fr[lit >> 1] = L(prev, nxt)
            for lhs, r0, r1 in ands:
                z = new()
                fr[lhs >> 1] = z
                a, b = L(fr, r0), L(fr, r1)
                cls += [[-z, a], [-z, b], [z, -a, -b]]
            if t == 0:   # reset functions: latch = its reset literal in the initial frame
                for j, (lit, nxt, rst) in latches:
                    if rst not in (0, 1, lit):
                        x, r = fr[lit >> 1], L(fr, rst)
                        cls += [[-x, r], [x, -r]]
            # ok_t = all constraints hold at steps 0..t
            cs = [L(fr, c) for c in self.constraints]
            if ok_prev is not None:
                cs.append(ok_prev)
            if cs:
                ok = new()
                for c in cs:
                    cls.append([-ok, c])
                cls.append([ok] + [-c for c in cs])
            else:
                ok = None
            bads = [L(fr, b) for b in self.properties()]
            for bl in bads:
                p = new()
                cls += [[-p, bl]]
                if ok is not None:
                    cls.append([-p, ok])
                props.append(p)
            ok_prev = ok
            prev = fr
        cls.append(props if props else [FALSE])
        return n[0], cls, info

    def trace_from_model(self, model, info, k):
        """Input sequence and free initial values from a solver model (dict var -> 0/1)."""
        xs = [[(model.get(v, 0) if v is not None else 0) for v in row] for row in info["input_var"]]
        init = {j: model.get(v, 0) for j, v in info["init_var"].items()}
        return xs, init


def _val(v, lit):
    return v[lit >> 1] ^ (lit & 1)


def _varint(buf):
    x, shift = 0, 0
    while True:
        b = buf.read(1)
        if not b:
            raise ValueError("unexpected end of binary AND section")
        b = b[0]
        x |= (b & 0x7F) << shift
        if not b & 0x80:
            return x
        shift += 7


def _enc_varint(x):
    out = bytearray()
    while x >= 0x80:
        out.append((x & 0x7F) | 0x80)
        x >>= 7
    out.append(x)
    return bytes(out)
