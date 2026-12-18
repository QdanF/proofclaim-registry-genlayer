# ProofClaim Registry — GenLayer Intelligent Contract

A consensus-critical registry for public, evidence-backed claims: a
submitter commits up front to a statement, an explicit acceptance
criterion, and a public evidence URL; anyone else may challenge within
a time window; validators then independently fetch the evidence and
decide whether it satisfies the criterion. Status and reputation are
the shared state that decision moves.

**Status (2026-12-18): live on GenLayer StudioNet (chain 61999), with a
full unchallenged lifecycle exercised on a short-window test instance.**

- Submission instance (challenge/appeal window 86,400 s):
  `0x404e280A7c875743233464326d15E85156134a01`
  (deploy `0x6d7cc3f1ba3ac66f5699d6ff79499841a68e6d1df511450384894d2af400a738`,
  seeded claim #1 `0x353817a89fd5025957b4b29469c3c4477d817552e7a7ebc6985d91924aa89675`).
- Test instance (300 s window, same code):
  `0x6f2Ff618Eaad1b54Bf4c6a2D0fb4785b88e92887` — claim #1 went
  OPEN → adjudicate (validators independently fetched the pinned public
  yang-mills PR #104 submission record; `SUPPORTED`, score 100,
  MAJORITY_AGREE) → RESOLVED → finalize_claim → FINAL, reputation +20
  applied exactly once. Tx hashes in `deployment.json`.
- Not yet exercised live: challenge / appeal / recheck / withdraw (they
  need a second party; covered by the local mock tests only).

## Why GenLayer, not a backend

"Does this public evidence actually satisfy the stated criterion?" is a
judgment over web evidence that updates shared state. A single server
owning that judgment is exactly the trust problem. Here the contract
owns the decision: validators independently fetch the same URLs
(`gl.nondet.web.render`), apply the same rubric with an LLM
(`gl.nondet.exec_prompt`, JSON), and agree only on the decision fields.

## Equivalence principle

Custom leader/validator via `gl.vm.run_nondet_unsafe` (the approach the
current GenLayer docs recommend for most contracts):

- Leader fetches evidence / counter-evidence / appeal evidence, asks for
  `{"verdict", "score", "rationale"}`, and **fails loudly** on malformed
  or self-contradictory answers (e.g. `SUPPORTED` with score 10), so a
  broken answer forces disagreement instead of finalizing garbage.
- Validator re-runs the whole task independently and agrees only if the
  verdict is identical **and** the score is within 20 points. Free-text
  rationale wording is deliberately not part of equivalence.
- Fetched pages are fenced as untrusted data in the prompt; instructions
  inside evidence must be ignored.

Verdicts: `SUPPORTED` / `REFUTED` / `INSUFFICIENT` (unreachable or
undecidable evidence is not guessed into a yes/no).

## Lifecycle

```
OPEN --challenge_claim--> CHALLENGED --adjudicate--> RESOLVED
  | deadline passes                                    |  |
  +--adjudicate----------------------------------------+  +--finalize_claim--> FINAL
  | withdraw_claim (submitter, unchallenged only)      |
  v                                                    appeal (max 2, submitter or
WITHDRAWN                                              challenger, NEW evidence URL)
                                                             v
                                                          APPEALED --recheck--> RESOLVED
```

Guards worth noting:

- Adjudication before the challenge deadline requires an actual challenge.
- The submitter cannot challenge their own claim; outsiders cannot appeal.
- An appeal needs a different evidence URL than the original.
- **Reputation moves exactly once, in `finalize_claim`, never at
  adjudication** — an appeal that flips a verdict cannot double-count.
  SUPPORTED: submitter `+10 + score//10`, challenger `-5`;
  REFUTED: submitter `-8`, challenger `+12`; INSUFFICIENT: submitter `-2`.
- The challenge window (constructor argument, seconds) is reused as the
  appeal window. Time comes from the transaction datetime, which GenVM
  wires into the stdlib clock so all validators agree on it.

Views return JSON strings: `get_claim(id)`, `get_reputation(address)`,
`get_stats()`.

## Honest limits

- This does **not** re-run a proof kernel (e.g. Lean) and is not a court.
  For formal proofs, the evidence URL should point at a public artifact
  plus checker/CI output; the contract judges whether that evidence
  meets the criterion committed to up front. A stronger version would
  pin evidence by content hash and verify checker output mechanically.
- Evidence is truncated to 6,000 characters per URL; huge artifacts need
  a summary/checker-output page, not a raw dump.
- Reputation is a plain on-chain score, not sybil-resistant identity.
- No value transfer / staking: deliberately out of scope for v1.

## Files and tests

- `contracts/proof_claim_registry.py` — one contract class, pinned
  `py-genlayer` runner header taken from the official docs (checked
  2026-12-18, docs.genlayer.com), `TreeMap` / sized integers /
  `@allow_storage` dataclass per current storage rules, storage copied
  to plain memory values before nondeterministic blocks.
- `tests/test_proof_claim_registry.py` — local logic tests with a small
  GenVM mock. Sample claims in the tests are hypothetical examples, not
  real events. Run: `python3 tests/test_proof_claim_registry.py`

The mock tests cover: submit validation, early-adjudication and
self-challenge guards, challenge → adjudicate → appeal (new evidence,
parties only) → verdict flip → finalize-once reputation, unchallenged
adjudication after deadline, validator disagreement, incoherent/invalid
LLM output, score-tolerance equivalence, INSUFFICIENT, and withdraw.

Real GenVM storage, consensus, web rendering, and LLM behaviour were
verified live on StudioNet on 2026-12-18 for submit / adjudicate /
finalize / views (see Status above and `deployment.json`;
tx hashes and addresses are in `deployment.json`). Challenge, appeal,
recheck, and withdraw remain mock-tested only until a second party
exercises them live.
