# Contributing

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
python -m pytest        # or: python -m unittest discover -s tests
ruff check . && mypy
```

The test suite is written with `unittest`, so it also runs with no dependencies
via `python -m unittest discover -s tests`. The tests share `tests/helpers.py`
(the golden vectors and a fake transport).

## The one thing to get right: signature parity

The SDK's core job is reproducing a byte-exact, order-sensitive HMAC that
GetPayIn rebuilds independently. The signature is
`base64(hmac_sha256(<the signed field values joined with no separator>))`, in the
field order the API documents for each endpoint, skipping fields that are absent.

Because the SDK uses snake_case parameters that match the wire names, **the order
of fields in `src/getpayin/_field_orders.py` must match the documented field order
of the endpoint**, minus `token`/`signature` (and `payment_mode`, which is sent
with `signed=False`).

When you touch an endpoint:

1. Read the endpoint's field order in the GetPayIn API reference.
2. Mirror that order in the `EndpointSpec`. `build_signed_body` signs the values
   in that order — order is not something the type checker can verify for you.
3. Add a golden vector (below).

### Version 2 signatures

Every signed request also carries `signature_v2`: `request:<route name>`, then
`field=value` lines sorted by byte order, escaped, with lists expanded one line
per element (`items.0.product_id`, `images.0`, and an empty list as `images=`).
Each `EndpointSpec` names the route in `operation`; it must be the API's route
name, because version 2 binds the signature to it. A field marked `signed=False`
is sent but belongs in neither signature. Text is trimmed like GetPayIn trims it
(`src/getpayin/_trim.py`), except
`return_state`, and a value that is blank after trimming signs as empty. The
products and customers calls sign with version 2 only.

### Golden vectors

`tests/golden-signatures.json` (version 1) is shared with the JS SDK and generated
by PHP using the same signing primitive as GetPayIn.
`tests/golden-signatures-v2.json` holds the version 2 vectors for every request,
webhook and return link. GetPayIn produces both files with its own signing code, so
do not edit them by hand.

They are what prove the Python, JS and PHP implementations agree byte-for-byte.

Each version 1 case pairs a camelCase `input` with `values` (the exact ordered
concatenation GetPayIn builds) and the `expected` signature.
`test_golden_signatures.py` asserts both that `build_signature(values)` produces
`expected` and that `build_signed_body` derives the same signature from structured
input. `test_request_signature_v2.py` does the same for every case of the version 2
file, and no case may be skipped.

**Adding a field to an endpoint without adding a golden case means that field's
position is untested.**

## Webhooks: which fields are signed

Requests sign exactly the fields `_field_orders.py` lists. Webhooks work the other
way round. GetPayIn signs every field of a webhook except `signature`,
`signature_v2` and a short list of fields it sends unsigned (such as `auth_code`),
so a new webhook field is signed unless it is on that list.

Version 2 follows that rule: `_UNSIGNED` in `src/getpayin/webhooks.py` holds the
fields GetPayIn leaves out, and every other field of a payload is signed by name.
Version 1 signs a fixed sequence, so `_MANDATE_SIGNED` and `_TOKENIZATION_SIGNED`
must match which fields GetPayIn signs, and because presence is detected with
`in payload`, it is a strict either/or:

| GetPayIn behavior                    | Version 1 block list    | Version 2           |
| ------------------------------------ | ----------------------- | ------------------- |
| Signs the field                      | **must** list it        | **must not** be in `_UNSIGNED` |
| Sends it unsigned                    | **must not** list it    | **must** be in `_UNSIGNED`     |

Getting it backwards breaks verification for every webhook carrying that field.

## Retry safety

Requests are only ever replayed when replaying cannot double-charge: GETs,
anything carrying an `Idempotency-Key`, and calls explicitly flagged
`replay_safe` (pure reads such as check-status). The default for a POST is "do
not retry"; override it only deliberately.

A key counts only on an endpoint the server honors it on. Mark such an
`EndpointSpec` with `idempotent=True`; on every other endpoint the resource drops
the key, so it is never sent and never makes a replay look safe. Today that is
init, `vcc/charge`, `tokens/charge`, refund and `recurring/init`, plus the products
and customers creates, which always send one.

## Style

- Explicit type hints; the package ships `py.typed` and is checked with `mypy --strict`.
- The package supports Python 3.8, and CI runs the tests on 3.8, 3.11 and 3.13. Keep
  every module on `from __future__ import annotations`, and use no `match`, no
  runtime `X | Y` or `dict[...]` outside annotations, and no `str.removeprefix`.
- Keep runtime dependencies at zero — the standard library only.
- Prefer a docstring explaining _why_ over an inline comment restating _what_.

## Releasing

1. Bump the version in **two** places — they must agree:
   - `[project].version` in `pyproject.toml`, and
   - `__version__` in `src/getpayin/_version.py` (the User-Agent would otherwise
     report a stale version).
2. Update `CHANGELOG.md`.
3. Tag the release `v<version>` and publish to PyPI.
