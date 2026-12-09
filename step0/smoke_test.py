"""Step 0.8 - Protegrity AI Developer Edition smoke test (synthetic data only)."""
import os
import sys

from appython import Protector

REQUIRED = ["DEV_EDITION_EMAIL", "DEV_EDITION_PASSWORD", "DEV_EDITION_API_KEY"]
missing = [v for v in REQUIRED if not os.environ.get(v)]
if missing:
    sys.exit(f"Missing env vars: {missing}. Are you inside the repo with direnv allowed?")

CCN = "4111111111111111"      # public Visa TEST number, not a real card
NAME = "Maria Garcia"         # fake person
results = []


def check(name, fn):
    """Run one test; record PASS / FAIL / ERROR without crashing the whole script."""
    try:
        ok, detail = fn()
        results.append((name, "PASS" if ok else "FAIL", detail))
    except Exception as e:
        results.append((name, "ERROR", f"{type(e).__name__}: {e}"))


protector = Protector()
su = protector.create_session("superuser")   # testing-only user that can do everything


def roundtrip():
    tok = su.protect(CCN, "ccn")
    back = su.unprotect(tok, "ccn")
    return tok != CCN and back == CCN, f"token starts {tok[:4]}..."


def determinism():
    a, b = su.protect(CCN, "ccn"), su.protect(CCN, "ccn")
    return a == b, "same input -> same token" if a == b else "tokens differ!"


def admin_protect_only():
    admin = protector.create_session("admin")
    tok = admin.protect(CCN, "ccn")
    back = admin.unprotect(tok, "ccn")
    return tok != CCN and back != CCN, f"admin saw clear value? {back == CCN}"


def leading_zeros():
    a = su.protect("001234567", "fpe_numeric")
    b = su.protect("1234567", "fpe_numeric")
    back = su.unprotect(a, "fpe_numeric")
    ok = len(a) == 9 and len(b) == 7 and a != b and back == "001234567"
    return ok, f"len(a)={len(a)} len(b)={len(b)} zeros kept={back == '001234567'}"


def bulk_protect():
    vals = ["111223333", "222334444", "333445555"]
    toks, codes = su.protect(vals, "ssn")
    return len(toks) == 3 and all(c == 6 for c in codes), f"codes={codes}"


for n, f in [("round trip (ccn)", roundtrip),
             ("determinism", determinism),
             ("admin protect-only", admin_protect_only),
             ("leading zeros (fpe_numeric)", leading_zeros),
             ("bulk protect (ssn)", bulk_protect)]:
    check(n, f)

# Role matrix: who sees the real value for PII (name) vs PCI (card)?
name_tok, ccn_tok = su.protect(NAME, "name"), su.protect(CCN, "ccn")
print("\nRole matrix (CLEAR = saw real value, BLOCKED = did not):")
for user in ["finance", "hr", "marketing"]:
    s = protector.create_session(user)
    row = []
    for label, tok, clear, de in [("PII", name_tok, NAME, "name"),
                                  ("PCI", ccn_tok, CCN, "ccn")]:
        try:
            row.append(f"{label}={'CLEAR' if s.unprotect(tok, de) == clear else 'BLOCKED'}")
        except Exception as e:
            row.append(f"{label}=ERROR({type(e).__name__})")
    print(f"  {user:<10} " + "  ".join(row))

print("\nChecks:")
for name, status, detail in results:
    print(f"  [{status}] {name}: {detail}")
