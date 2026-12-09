"""Step 1.2 — which Protegrity data elements accept our field formats? (synthetic values, no clear output)"""
from appython import Protector

su = Protector().create_session("superuser")
SAMPLES = [
    ("ssn",         "900123456"),
    ("ccn",         "4000001234567899"),
    ("name",        "Maria"),
    ("email",       "maria.garcia1@example.com"),
    ("phone",       "5125550147"),
    ("address",     "123 Main Street"),
    ("city",        "Denton"),
    ("zipcode",     "07302"),
    ("datetime",    "1990-05-17"),
    ("datetime",    "1990/05/17"),
    ("fpe_numeric", "0012345678"),
]
for de, val in SAMPLES:
    try:
        tok = su.protect(val, de)
        back = su.unprotect(tok, de)
        same_len = "same length" if len(tok) == len(val) else f"len {len(val)}->{len(tok)}"
        print(f"[{'PASS' if back == val else 'FAIL'}] {de:<12} fmt={val[:4]}…  {same_len}")
    except Exception as e:
        print(f"[ERROR] {de:<12} fmt={val[:4]}…  {type(e).__name__}: {e}")
