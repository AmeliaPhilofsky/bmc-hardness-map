# bmc-hardness-map
Mini project: mapping which circuit structures classical SAT/BMC solvers struggle with, to find candidates for quantum hand-off

Phase 1 instances are satisfiable by construction (planted solutions). Phase 2 adds unsatisfiable equivalence miters on the same circuits (`gen_miter.py`), with DRAT proof checking; HWMCC benchmarks come after.

## Files

| File | What it does |
|---|---|
| `circuits.py` | Circuit model, simulation, CNF encodings, Verilog writer (shared) |
| `gen_xor.py` | Generates the instances and `manifest.jsonl` |
| `run_bench.py` | Runs every solver configuration, writes a resumable CSV |
| `summarize.py` | Medians / timeouts per point, lists wrong answers |
| `seq.py`, `gen_seq.py` | Sequential circuits (registers, unrolled to bound k) |
| `miter.py`, `gen_miter.py` | Equivalence miters: each circuit against a restructured equivalent copy (UNSAT) |
| `test_miter.py` | Exhaustive correctness checks of the miters on small circuits |
| `bmc_aig.py`, `select_hwmcc.py`, `gen_bmc.py`, `filter_bmc.py` | Real BMC problems: AIGER reader and unroller, HWMCC'25 selection, CNFs per bound, triviality filter |
| `test_bmc_aig.py` | Exhaustive checks of the AIGER reader and unroller |
| `enum_image.py` | Exhaustive bit-parallel simulation over all inputs (proves UNSAT twins) |
| `check_proofs.py` | Second pass: re-solves UNSAT answers with a DRAT proof and checks it with drat-trim |
| `run_xor_main.sh`, `run_xor3_main.sh`, `run_depth.sh`, `run_seq_pilot.sh`, `run_miter_pilot.sh`, `run_miter_grid.sh` | One-command runs for each study |

All of it is standard-library Python (works with Rocky 9's `python3`). Run everything from `bash`, not tcsh.

## Property card: XOR-mix sweep

**Question.** At fixed circuit size, how do classical solver effort and runtime change as the share of XOR gates goes from 0% to 100%?

**Circuits.** Random combinational circuits with I inputs, I outputs and N = 8·I gates (default). Each gate reads from the previous 2·I signals (this window controls depth). Per random seed, the wiring and all inversions are fixed; only gate *types* change with XOR%, and the XOR sets are nested (the 20% circuit = the 10% circuit's XORs + more).

**Non-XOR gate.** Default `mux` (`s ? a : b`, balanced and nonlinear). The option `--nonlinear and` uses AND/OR gates instead. *Why the default is MUX:* random AND/OR circuits this deep drift toward near-constant outputs. In the pilot generation, 100% of 0%-XOR AND circuits were flagged degenerate (mean output bias 0.39), falling to ~0.02 at 100% XOR. That would make low-XOR instances look easy for reasons unrelated to XOR. With MUX the bias stays ≤ 0.06 at every XOR level, so XOR% is the only thing changing. Running a few AND seeds alongside is useful to show this confound in the report.

**Property: planted preimage.** Choose a random input x\*, set target = C(x\*), and ask: *is there an input x with C(x) = target?* The answer is SAT by construction. This is a search problem, the kind Grover's algorithm addresses, and the same shape as cryptanalytic preimage attacks. In Verilog it is `assert (y != target)`, so for SBY/EBMC a FAIL (counterexample) = SAT.

**Encodings (same circuit, three CNF files).**
- `tseitin.cnf`: XOR as its 4 direct clauses, MUX as 4 clauses, AND as 3.
- `aig.cnf`: XOR and MUX first decomposed into AND gates (what a Yosys/ABC flow produces), then encoded. Hides XOR structure.
- `xnative.cnf`: XORs as CryptoMiniSat native `x` clauses (only CMS reads this).

All three were checked exhaustively against the circuit on small instances (every input assignment, plus every single-gate flip must violate a clause).

**Futility guards.**
- No gate reads the same signal twice. Every primary input is used.
- Every output structurally depends on ≥ 50% of the inputs (regenerated otherwise).
- Random simulation (512 samples) flags outputs that are constant or duplicate another output: column `degenerate`, excluded from summaries by default.
- Every SAT answer from a CNF solver is verified by simulating the circuit on the returned inputs (`verified`). Wrong answers are printed in red.
- Solver effort (conflicts) is recorded: near-zero conflicts mean the instance was decided by preprocessing, not search.

**Expected pattern.** Plain CDCL (Kissat, CaDiCaL) should get harder as XOR% rises; at 100% XOR the problem is linear and CryptoMiniSat with Gaussian elimination should solve it almost instantly. The mixed middle region is the candidate zone where no classical method has a structural shortcut.

## Configurations (`run_bench.py --configs ...`)

| Config | Solver | Input |
|---|---|---|
| `kissat`, `cadical` | Kissat, CaDiCaL | tseitin.cnf |
| `cms` | CryptoMiniSat, default | tseitin.cnf |
| `cms_gauss` | CryptoMiniSat, Gaussian elim. always on | tseitin.cnf (XORs must be detected) |
| `cms_gauss_xnat` | CryptoMiniSat, Gaussian elim. always on | xnative.cnf (XORs given directly) |
| `kissat_aig`, `cadical_aig` | Kissat, CaDiCaL | aig.cnf (encoding study) |
| `sby_yices` | SBY + smtbmc/Yices, depth 1 | top.v |
| `ebmc_cadical`, `ebmc_minisat` | EBMC 6.1, bound 1 | top.v |

CNF solvers run with `--solver-seeds` different random seeds (default 3). SBY/EBMC run once, on circuit seeds below `--tool-seeds` (default 2).

## Output columns (`results/*.csv`)

instance, family, nonlinear, inputs, gates, xor_pct, n_xor, circuit_seed, depth, degenerate, config, solver_seed, verdict (SAT/UNSAT/TIMEOUT/UNKNOWN), expected, verified, timeout, wall_s, cpu_s, peak_mem_mb, conflicts, decisions, propagations, restarts, vars, clauses, xor_clauses, returncode, host, date, log, proof, proof_s, proof_mb (the last three only with `--proof`).

Wall/CPU time and peak memory come from the kernel for each run (CPU includes the tool's child processes). Raw logs in `results/logs/` are kept only for wrong or unknown answers (`--keep-logs all` keeps every log); `check_proofs.py` likewise keeps proof logs only for failed or unchecked proofs. Every number used in the analysis is in the CSVs.

## Notes on timing quality

- Runs execute in parallel; parallel runs share memory bandwidth, so absolute times carry some noise. Keep `--workers` well below the core count and check `uptime` before starting (other people use the server).
- Record the machine: `lscpu | grep "Model name"` and `uptime` at start and end.

## Property card: combinational → sequential (draft for review)

**Question.** Holding the logic per time step fixed, how does solver effort change as more of the circuit becomes state (registers fed back to the next step), and as the BMC bound k grows?

**Circuit.** One random step function: I primary inputs plus R current-state bits go in; O observed outputs plus R next-state bits come out; N gates per step (fixed across R). The initial state is a fixed random constant. BMC unrolls the step function k times. The XOR fraction and MUX gate work as in the XOR study.

**Property: planted trace.** Choose a random input sequence, simulate k steps and record the outputs. Question: is there an input sequence that reproduces the recorded outputs? SAT by construction; every model is checked by simulating k steps.
- `--observe all` (default): outputs must match at *every* step. Free bits = k·I, constrained bits = k·O, so the solution count stays near one at every R.
- `--observe last`: only step k−1 is checked.

**The knob.** With R = 0 the steps are independent: the problem is k separate combinational preimage problems of I bits each (fully combinational end point). Each added register couples the steps, so later outputs depend on earlier inputs. Unrolled size (k·N gates) and free bits (k·I) stay the same across R; only the coupling changes.

**Bound sweep.** Same circuit, more steps. Bound sweeps use prefix-consistent planted sequences (the k=4 trace is the start of the k=8 trace).

**Futility guards (in the manifest).** `obs_state_support` (how much of the state the outputs read; ~1.0 = fully mixed) and `next_input_support` (how much of the input enters the state). Instances with R > 0 and `obs_state_support` < 0.25 are marked `state_weak`, since they would be combinational in disguise. Degenerate (constant/duplicate) outputs are flagged as before.

**Tool details.** CNF solvers get the unrolled CNF (inputs are variables 1..k·I, step t bit i → t·I+i+1). SBY runs `depth k`; EBMC runs `--bound k−1` (k−1 transitions = steps 0..k−1). The Verilog uses a step counter and an `ok` register, and asserts that the trace is *not* reproducible, so a counterexample (FAIL/REFUTED) = SAT.

**Checks done.** For small circuits (1–2 inputs, 0–3 registers, 3–4 steps) every input sequence was enumerated: all three CNF encodings have exactly as many solutions as brute-force simulation, the Verilog netlist evaluates identically to the simulator, and the targets embedded in the Verilog match.

## Property card: equivalence miters (UNSAT)

**Question.** Are the circuit structures that are hard to *satisfy* also hard to *refute*? Proving that no solution exists is where the literature locates XOR hardness, and the sub-problems CDCL gets stuck on are often unsatisfiable.

**Circuits.** Exactly the circuits of the SAT studies: same topology, seeds, wiring and nested XOR sets (`gen_miter.py` takes the same size, window, XOR and seed options as `gen_xor.py`).

**Property: equivalence miter.** Each circuit C is paired with a copy C' that computes the same function from different gates, and the question is whether some input x gives C(x) != C'(x). The answer is UNSAT by construction. The copy rewrites each gate:
- MUX `s ? A : B` becomes `(s & A) | (~s & B)` or `B ^ (s & (A ^ B))` (chosen at random per gate);
- XOR3 `A ^ B ^ S` becomes two 2-input XORs, with the association chosen at random;
- AND stays AND.

With `--restructure local` (the default) every gate of C still has an equivalent point inside C' (as after light logic synthesis). The width-grid run showed that Kissat merges most of these points (on one wide 80%-XOR miter it substituted 1,323 variables, about 86% of the 1,536 gates), so these miters are easy at every width.

With `--restructure linear` each XOR region of C' is rebuilt from scratch: the parity that every needed XOR signal computes over the region's inputs (primary inputs and MUX outputs) is rebuilt as a randomly shaped tree of 2-input XORs, starting from the closest parity already built. Inner XOR signals then have no partner: at 90% XOR only about 37% of the original gates still have one, at 100% XOR about 4%. MUX outputs necessarily keep their partner, so 0% XOR is the same as `local`. The copy grows at 50-80% XOR (up to about 14x the gates), so each manifest line records `gold_matched` (share of original gates with a partner in C', from 256-sample random simulation), `copy_matched` and `copy_nodes`, to separate "harder because larger" from "harder because unshared". Names start with `mil` instead of `mit`. In Verilog the miter asserts `y == z`, so for SBY/EBMC a PASS/PROVED = UNSAT.

**Encodings.** The same three as the SAT studies (`tseitin`, `aig`, `xnative`), applied to both circuits and to the output comparison. Inputs are variables 1..I.

**Checking UNSAT answers.** The timed runs write no proofs, so their times compare directly with the SAT studies and nothing large is written while 20 solvers run. Afterwards `check_proofs.py` re-solves each Kissat/CaDiCaL UNSAT answer (solver seed 0) with a DRAT proof, checks it with `drat-trim`, deletes it, and writes one row per check (`proof` = VERIFIED / FAILED / UNCHECKED / SKIPPED_SIZE / SKIPPED_RESOLVE, with `proof_mb` and `proof_s`). It uses few workers (4 by default), waits while the proof folder has less than `--min-free-gb` free, and stops any proof that grows past `--max-proof-gb`, so a shared `/tmp` is never filled. A FAILED proof is printed in red. CryptoMiniSat, SBY and EBMC UNSAT answers are not proof-checked. Any SAT answer on a miter is reported as wrong; the harness also simulates both circuits on the returned input (`verified=1` would mean the copy is not equivalent, i.e. a generator bug). (`run_bench.py --proof` can also write proofs during the timed runs, but that slows the solvers and is not used by the run scripts.)

**Checks done.** `test_miter.py` (both copy types): on 240 small circuits (3-8 inputs, MUX/XOR3, MUX/XOR and AND/XOR gate sets, 0-100% XOR) the copy matches the original on every input, and in all three encodings every input assignment runs into a conflict by unit propagation, which proves the CNF unsatisfiable. With one copy gate broken, the CNF models are exactly the inputs where the circuits differ.

**Setup on the server.** `drat-trim` is needed for `--proof`:
```bash
git clone https://github.com/marijnheule/drat-trim.git ~/drat-trim && make -C ~/drat-trim
export PATH=~/drat-trim:$PATH        # tcsh: setenv PATH ~/drat-trim:$PATH
```
Proofs go to `PROOF_TMP` (default `/tmp`), one per proof worker at a time, and are deleted after checking; check free space with `df -h /tmp ~` first.

## Property card: SAT vs UNSAT twins at every XOR density

**Question.** Does XOR density affect proving that no solution exists the way it affects finding one?

**Instances.** `gen_xor.py --unsat-twin` writes, for every circuit of the XOR study design, its planted-preimage SAT instance and an UNSAT twin: the same circuit, encodings and question, with the fewest target bits flipped (usually one) so that no input reaches the target. Unreachability is proven by simulating all 2^inputs inputs bit-parallel (`enum_image.py`), so twins exist only up to 24 inputs. If no target within 3 flipped bits is unreachable (a bijective circuit, typically pure XOR), the circuit gets no twin and the generator says so. The manifest records `preimages` (exact solution count of the SAT twin) and `flipped_bits`. Without `--unsat-twin` the generator's output is byte-identical to before.

**Checks.** `enum_image.py` matches the reference simulator on every input of circuits with 3-10 inputs, and its preimage sets match brute force. On 88 instances with 6-10 inputs, every UNSAT twin has no model in any encoding and every SAT twin has exactly the recorded number of models. On the server, UNSAT answers are DRAT-checked and SAT answers simulated as before.

**Run.** `run_twin.sh`: 12, 16, 20, 24 inputs, 24 gates per input, XOR 0-100%, 5 circuits each.

## Property card: real BMC problems (HWMCC'25)

**Question.** Where is the wall for real designs? For a design whose safety property holds, bounded model checking is unsatisfiable at every bound k, and the bound is a natural size knob.

**Benchmarks.** HWMCC'25 bit-level safety track (Zenodo record 17428464). `select_hwmcc.py` takes designs that at least one model checker proved safe with a checked certificate (and none found unsafe), keeps those whose cone of influence has at least 8 latches, at most 20,000 AND gates and at least one input, at most 3 per design family, plus 5 certified-unsafe designs as controls.

**Unrolling.** `bmc_aig.py` reads binary and ASCII AIGER 1.9 (latch resets 0 / 1 / uninitialized / reset function, bad-state properties, invariant constraints; old-style output properties if there are no bad states) and unrolls only the cone of influence. Question at bound k: is some bad literal 1 at some step t <= k with all constraints holding at steps 0..t? `gen_bmc.py` writes one CNF per bound (1, 2, 4, ..., 256) until a CNF would exceed 1M clauses.

**XOR density of real designs.** Real designs cannot be set to an XOR level, so it is measured: `Aig.structure()` recognizes the three-AND patterns that encode XOR/XNOR and MUX in an AIG, and `xor_frac` is the share of AND gates (in the cone of influence) inside XOR patterns. On circuits of the XOR study converted to AIGER it finds exactly 2 XOR patterns per 3-input XOR gate and 1 pattern per MUX, so both studies sit on one scale: 30%, 50% and 80% XOR gates measure xor_frac 0.46, 0.67 and 0.89. `select_hwmcc.py` spreads the safe designs over xor_frac bins (0-0.05, 0.05-0.2, 0.2-0.4, 0.4-0.6, 0.6-1) so every density is covered as far as HWMCC'25 allows, and prints how many designs each bin had.

**Not trivial.** `filter_bmc.py` drops safe designs that Kissat still solves in under 1 s with fewer than 2,000 conflicts at the largest calibrated bound (16 or 64): they would show no wall within the size limit.

**Checks.** `test_bmc_aig.py`: 400 random small AIGs (all the features above), bounds 0-3, every input sequence and free initial value: the CNF has a model exactly when simulation reaches a bad state, and binary/ASCII files read back identically. On the server: Kissat/CaDiCaL UNSAT answers are DRAT-checked; any SAT answer is re-simulated through the AIG (`verified`), so on unsafe controls a real counterexample confirms the reader and unroller on real files, and a SAT answer on a certified-safe design is reported as wrong.

**Run.** `run_hwmcc.sh` (downloads ~92 MB to `~/hwmcc25`, CNFs to `/tmp/$USER-hwmcc`).

**Extension (`run_hwmcc2.sh`).** The first run stopped 26 of 34 designs at the 1M-clause cap before any wall, so the extension raises the cap to 4M clauses and the bound to 512, and selects up to 80 safe designs (the first 40 are the same). It runs in stages of increasing bound; before each stage, `gen_bmc.py --results` skips instances already run (results from the first run are reused) and bounds above a design's wall (the smallest bound at which every solver timed out). Each stage's CNFs are deleted after solving and proof checking (proofs only for UNSAT answers that took at most 120 s), so `/tmp` holds one stage at a time. Safe to rerun if interrupted.

## Audit of the XOR study (10 Nov)

**Confound found: the original XOR sweep changed the wiring, not just the gate function.** The MUX gate reads three wires (`s ? a : b`); the original 2-input XOR reads two. Turning a MUX into an XOR therefore dropped a wire. Going from 0% to 100% XOR removed one third of all wires and about 30% of the true logic depth (e.g., 64 inputs × 2,048 gates: 6,144 → 4,096 wires, depth 91 → 63). Size and depth are the strongest hardness knobs measured so far, so part of the "more XOR = easier" trend in `xor_main.csv` may come from the circuits getting shallower. The `depth` column in that run also ignored the select wire; `true_depth` is now recorded.

**Fix: `--xor-arity 3` (now the default).** XOR gates become `a ^ b ^ s` on the same three wires the MUX reads. Wiring, wire count and depth are identical at every XOR level (checked on all main-study sizes), outputs stay balanced (bias ≤ 0.04), no instance is degenerate, and the 0% circuits are byte-identical to the original run. All three encodings of the new gate were checked exhaustively. `run_xor3_main.sh` reruns the main study with this design.

**Inherent difference that remains: number of solutions.** MUX gates discard information (the unselected input is lost), XOR gates keep it. Exact counts on 16-input circuits: 0% XOR has a median of ~740 preimages of the planted target (out of 65,536 inputs); 50% has ~25; 100% has ~2. More solutions should make search *easier*, so this works against the observed trend rather than explaining it. It matters for the quantum comparison, since Grover's cost scales with √(N/M) for M solutions.

**Property type.** All instances are satisfiable (planted). The classical hardness of XOR in the literature mostly concerns *proving unsatisfiability* (parity reasoning has exponential resolution lower bounds) and large, mostly-linear systems. In mixed circuits, XOR gates help unit propagation: any two of a gate's values determine the third, while a MUX with an unknown select determines nothing.

## Results in this repository (Phase 1, 10–12 Nov 2026, babylon04)

All instances are satisfiable by construction (planted preimage / planted trace). Unsatisfiable properties come next.

| File | Study | Runs |
|---|---|---|
| `results/xor3_main.csv` | XOR mix, 3-input XOR design, 4 sizes × 0–100% XOR, 180 s timeout | 4,576 |
| `results/seq_main.csv` | Sequential: registers 0–64, bounds 4 and 8, 0% and 50% XOR, 300 s timeout | 2,048 |
| `results/seq_cms_default.csv` | Check of CryptoMiniSat timeouts with default settings | 160 |
| `results/grid.csv` | Width × XOR grid: 7 fan-in windows × 6 XOR levels, 64 inputs, 1,536 gates, 300 s timeout | 2,520 |

`grid_load.log` is the server load logged every 5 minutes during the grid run. Excluding the 12 grid runs on degenerate circuits, 9,292 runs are reported; none returned a wrong answer.

The first XOR run (2-input XOR, which dropped a wire per gate) and the calibration and pilot runs are not included: see "Audit of the XOR study" above.
