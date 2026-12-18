"""Local logic tests with a small GenVM mock.

What this proves: lifecycle guards, windows, appeal limits, verdict
parsing/coherence, validator equivalence (verdict + score tolerance),
and that reputation moves exactly once.
What it does NOT prove: real GenVM storage/consensus -- that needs
GenLayer Studio / gltest before any deployment claim.
Run: python3 -m pytest tests/ -q   (or: python3 tests/test_proof_claim_registry.py)
"""
import json
import sys
import types
import typing
from pathlib import Path

# ---- GenVM mock -----------------------------------------------------------
mock = types.ModuleType("genlayer")


class Address:
    def __init__(self, value):
        self.as_hex = str(value).lower()

    def __eq__(self, other):
        return isinstance(other, Address) and self.as_hex == other.as_hex

    def __hash__(self):
        return hash(self.as_hex)


class UserError(Exception):
    pass


class Return:
    def __init__(self, calldata):
        self.calldata = calldata


STATE = {"sender": Address("0x" + "a" * 40), "llm_queue": [], "web": {}}


def _exec_prompt(prompt, response_format=None):
    assert "untrusted data" in prompt  # injection guard must be present
    if STATE["llm_queue"]:
        return STATE["llm_queue"].pop(0)
    return {"verdict": "SUPPORTED", "score": 90,
            "rationale": "Evidence shows the theorem and a clean checker run."}


def _run_nondet_unsafe(leader_fn, validator_fn):
    result = leader_fn()
    if not validator_fn(Return(result)):
        raise UserError("CONSENSUS_DISAGREE")
    return result


class Contract:
    def __new__(cls, *a, **k):
        obj = super().__new__(cls)
        for name, ann in typing.get_type_hints(cls).items():
            origin = typing.get_origin(ann)
            if origin is dict:
                setattr(obj, name, {})
            elif origin is list:
                setattr(obj, name, [])
            elif ann is int:
                setattr(obj, name, 0)
            elif ann is str:
                setattr(obj, name, "")
            elif ann is bool:
                setattr(obj, name, False)
        return obj


def _identity(fn=None, **k):
    return fn if fn else (lambda f: f)


class _Message:
    @property
    def sender_address(self):
        return STATE["sender"]


gl = types.SimpleNamespace(
    Contract=Contract,
    public=types.SimpleNamespace(view=_identity, write=_identity),
    message=_Message(),
    vm=types.SimpleNamespace(UserError=UserError, Return=Return,
                             run_nondet_unsafe=_run_nondet_unsafe),
    nondet=types.SimpleNamespace(
        exec_prompt=_exec_prompt,
        web=types.SimpleNamespace(
            render=lambda url, mode="text": STATE["web"].get(url, "theorem foo : True -- checker: ok"))),
    storage=types.SimpleNamespace(copy_to_memory=lambda x: x),
)
mock.gl = gl
mock.Address = Address
mock.TreeMap = dict
mock.DynArray = list
mock.allow_storage = lambda c: c
for n in ("u8", "u32", "u64", "u256", "i256", "bigint"):
    setattr(mock, n, int)
mock.__all__ = ["gl", "Address", "TreeMap", "DynArray", "allow_storage",
                "u8", "u32", "u64", "u256", "i256", "bigint"]
sys.modules["genlayer"] = mock
sys.path.insert(0, str(Path(__file__).parent.parent / "contracts"))

import proof_claim_registry as m  # noqa: E402

A = Address("0x" + "a" * 40)
B = Address("0x" + "b" * 40)
C = Address("0x" + "c" * 40)
EV = "https://example.com/hypothetical/proof.txt"
EV2 = "https://example.com/hypothetical/ci-run-1"
CTR = "https://example.com/hypothetical/issue-2"


def fresh(window=3600):
    STATE.update(sender=A, llm_queue=[], web={})
    return m.ProofClaimRegistry(window)


def submit(r):
    STATE["sender"] = A
    return r.submit_claim("Hypothetical example theorem claim",
                          "Hypothetical: the artifact proves the stated example theorem.",
                          "Theorem present, checker clean, no sorry/admit gaps.",
                          EV)


def expect_error(fn, needle=""):
    try:
        fn()
    except UserError as e:
        assert needle in str(e), (needle, e)
        return
    raise AssertionError("expected UserError containing %r" % needle)


def test_submit_validation():
    r = fresh()
    expect_error(lambda: r.submit_claim("x", "y" * 20, "z" * 20, EV), "title")
    expect_error(lambda: r.submit_claim("Valid title", "y" * 20, "z" * 20,
                                        "http://insecure.example/x"), "https")
    expect_error(lambda: r.submit_claim("Valid title", "y" * 20, "short", EV), "criteria")
    assert submit(r) == 1 and json.loads(r.get_claim(1))["status"] == "OPEN"


def test_challenge_adjudicate_appeal_finalize_once():
    r = fresh(); cid = submit(r)
    expect_error(lambda: r.adjudicate(cid), "challenge window")   # too early
    expect_error(lambda: r.challenge_claim(cid, CTR, "I dispute this claim"), "own claim")
    STATE["sender"] = B
    r.challenge_claim(cid, CTR, "Checker output may contain a sorry gap.")
    assert r.adjudicate(cid) == "SUPPORTED"                        # mock LLM
    expect_error(lambda: r.finalize_claim(cid), "appeal window")  # window open
    STATE["sender"] = C
    expect_error(lambda: r.appeal(cid, EV2, "Outsider trying to appeal."), "only the")
    STATE["sender"] = B
    expect_error(lambda: r.appeal(cid, EV, "Same evidence again please."), "NEW evidence")
    r.appeal(cid, EV2, "New CI run should be re-examined closely.")
    # Appeal flips the verdict: leader + validator both see REFUTED
    STATE["llm_queue"] = [{"verdict": "REFUTED", "score": 20,
                           "rationale": "CI log shows a sorry in the claimed theorem."}] * 2
    assert r.recheck(cid) == "REFUTED"
    c = r.claims[cid]; c.resolved_at -= 3601                       # window passes
    assert r.finalize_claim(cid) == "REFUTED"
    # Reputation reflects ONLY the final verdict, exactly once
    assert json.loads(r.get_reputation(A.as_hex))["reputation"] == -8
    assert json.loads(r.get_reputation(B.as_hex))["reputation"] == 12
    expect_error(lambda: r.finalize_claim(cid), "RESOLVED")


def test_unchallenged_after_deadline_and_stats():
    r = fresh(window=0); cid = submit(r)
    assert r.adjudicate(cid) == "SUPPORTED"
    assert r.finalize_claim(cid) == "SUPPORTED"   # 0s appeal window
    assert json.loads(r.get_reputation(A.as_hex))["reputation"] == 19  # 10+90//10
    s = json.loads(r.get_stats())
    assert s["total_claims"] == 1 and s["by_status"] == {"FINAL": 1}


def test_validator_disagreement_and_incoherent_llm():
    r = fresh(window=0); cid = submit(r)
    STATE["llm_queue"] = [
        {"verdict": "SUPPORTED", "score": 90, "rationale": "Looks fully proven here."},
        {"verdict": "REFUTED", "score": 10, "rationale": "Validator sees a real gap."}]
    expect_error(lambda: r.adjudicate(cid), "CONSENSUS_DISAGREE")
    STATE["llm_queue"] = [{"verdict": "SUPPORTED", "score": 10,
                           "rationale": "Self contradictory answer."}]
    expect_error(lambda: r.adjudicate(cid), "incoherent")
    STATE["llm_queue"] = [{"verdict": "MAYBE", "score": 50, "rationale": "Not a verdict."}]
    expect_error(lambda: r.adjudicate(cid), "verdict must be")


def test_insufficient_and_withdraw():
    r = fresh(window=0); cid = submit(r)
    STATE["llm_queue"] = [{"verdict": "INSUFFICIENT", "score": 40,
                           "rationale": "Evidence page was empty, cannot decide."}] * 2
    assert r.adjudicate(cid) == "INSUFFICIENT"
    r.finalize_claim(cid)
    assert json.loads(r.get_reputation(A.as_hex))["reputation"] == -2
    cid2 = submit(r); STATE["sender"] = B
    expect_error(lambda: r.withdraw_claim(cid2), "only the submitter")
    STATE["sender"] = A; r.withdraw_claim(cid2)
    assert json.loads(r.get_claim(cid2))["status"] == "WITHDRAWN"


def test_score_tolerance_equivalence():
    r = fresh(window=0); cid = submit(r)
    STATE["llm_queue"] = [  # different wording/score, same decision -> agree
        {"verdict": "SUPPORTED", "score": 90, "rationale": "Checker clean, theorem present."},
        {"verdict": "SUPPORTED", "score": 75, "rationale": "Artifact matches the statement."}]
    assert r.adjudicate(cid) == "SUPPORTED"


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t(); print("PASS", t.__name__)
    print(f"{len(tests)} tests passed")
