# getpayin

[![CI](https://github.com/GetPayin-Tech/getpayin-python/actions/workflows/ci.yml/badge.svg)](https://github.com/GetPayin-Tech/getpayin-python/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/getpayin.svg)](https://pypi.org/project/getpayin/)
[![Python](https://img.shields.io/pypi/pyversions/getpayin.svg)](https://pypi.org/project/getpayin/)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Official **server-side** Python SDK for the GetPayIn payment integration API. It
wraps every integration endpoint with an idiomatic, typed API and computes the
order-sensitive HMAC-SHA256 signatures for you, so you never have to build them
by hand.

- Checkouts (`invoices.create`)
- Payment operations (`payments.void` / `refund` / `settle` / `reverse_authorization` / `check_status`)
- Server-to-server card charges (`vcc.charge`)
- Hosted card tokenization and stored-card charges (`cards.create_tokenization` / `charge` / `setup_authentication` / `complete_authentication` / `revoke`)
- Recurring mandates (`recurring.create` / `status` / `cancel` / `pause` / `resume` / `pay_early`)
- Saved products and customers, with statistics (`products` / `customers`)
- Webhook and return link verification (`webhooks.verify`, `return_links.verify`)

> **Server-side only.** Signing uses your secret `hash_token`. Never ship it to a
> browser or mobile client.

## Requirements

- Python **3.8+**
- **Zero runtime dependencies** — the default transport is built on the standard library

## Install

```bash
pip install getpayin
```

## Quick start

```python
import os
from getpayin import GetpayinClient

getpayin = GetpayinClient(
    public_token=os.environ["GETPAYIN_PUBLIC_TOKEN"],
    hash_token=os.environ["GETPAYIN_HASH_TOKEN"],  # secret — server-side only
    # base_url defaults to https://pay.getpayin.com
    # timeout defaults to 30.0 seconds (per attempt)
    # max_retries defaults to 2 (set 0 to disable retries)
)

checkout = getpayin.invoices.create(
    first_name="John",
    last_name="Doe",
    email="john@example.com",
    order_title="Gold Plan",
    order_amount="250.00",  # pass amounts as strings to control the exact wire form
    currency="USD",
    redirection_url="https://shop.example.com/return",
    webhook_url="https://shop.example.com/webhooks/getpayin",
)

# Redirect the payer to the hosted checkout:
print(checkout.checkout_url, checkout.invoice_id, checkout.expires_at)
```

For an embedded checkout you can render inside your own page, pass `iframe=True`
(sent in the request body but excluded from the signature, like `payment_mode`):

```python
checkout = getpayin.invoices.create(
    first_name="John",
    last_name="Doe",
    email="john@example.com",
    order_title="Gold Plan",
    order_amount="250.00",
    currency="USD",
    iframe=True,  # enable embedded/iframe checkout
)
```

Then embed the returned checkout URL on your page. The `<iframe>` needs `allow="payment *"` so Apple Pay and Google Pay work inside the frame, and your page must listen for the completion message — in iframe mode the checkout signals the parent via `postMessage` instead of redirecting:

```html
<iframe src="CHECKOUT_URL" allow="payment *"
        style="width:100%;min-height:640px;border:0" title="Secure checkout"></iframe>
<script>
  addEventListener('message', function (e) {
    if (e.origin !== 'https://pay.getpayin.com') return; // your API base origin
    if (!e.data || e.data.type !== 'getpayin_payment') return;
    window.location.href = e.data.success ? '/thank-you' : '/checkout?failed=1';
  });
</script>
```

> The embedding page's origin must exactly match your integration's registered **Origin**, or the browser blocks framing and the message never arrives.

### Matching a payment to your order

Pass your own id as `external_reference` (a string of at most 255 characters). It
comes back on every webhook and return link for the payment, **inside their
signatures**: `signature_v2` covers it on both. You can find the order by it
without keeping the invoice id.
Several payments may carry one reference; it is not a deduplication key.

Pass `return_state` (up to 128 letters, digits, `-` and `_`, and hard to guess) to
get it back unchanged as `state` on the return link. It is **not signed**, so
compare it with the value you stored: see [Return links](#return-links).

```python
import secrets

return_state = secrets.token_urlsafe(16)
getpayin.invoices.create(
    # customer + order fields
    external_reference="order-1057",
    return_state=return_state,
)
```

### Charging a saved customer or saved products

Save a customer with [`customers.create`](#customers) and pass its `id` as
`customer_id`: `first_name`, `last_name` and `email` are then optional, and the
payment is that customer's. Without a `customer_id` all three are required, and
the SDK raises `GetpayinValidationError` naming the one that is missing. A blank
`customer_id` counts as not sent.

Save products with [`products.create`](#products) and pass them as `items`
instead of `order_title`, `order_amount` and `currency`:

```python
checkout = getpayin.invoices.create(
    customer_id=customer.id,
    items=[
        {"product_id": beans.id, "quantity": 2},
        {"product_id": grinder.id, "quantity": 1},
    ],
    redirection_url="https://shop.example.com/return",
)
```

`items` takes 1 to 50 entries, each a product `id` and a whole `quantity` from 1
to 10000. The amount is the sum of price times quantity, with each product price in
hundredths of the major unit, never rounded. Every product must be priced in one currency. `currency`
is optional with `items`; when you send it, it must be that currency.
`order_title` and `order_amount` are refused with `items`. The same `items` work
on `cards.charge` (in place of `price`, `product` and `currency`) and on
`vcc.charge` (in place of `price` and `product`, with `currency_id` optional).

A call that does not use `customer_id` or `items` sends exactly the body and
signatures it always sent.

`invoices.create` also takes `tokenization_consent_text` (required to keep the
card when `mode` is `"fields"`: the exact wording the payer agreed to),
`installments_enabled` with `installments` (2 to 24) to offer installments, and
returns `external_reference`, `tokenization_id` and the `fields` block when they
apply. None of them is signed.

Both credentials are issued in the GetPayIn dashboard under **Settings → Payment
Integrations**. `public_token` is sent on every request; `hash_token` is the
secret used only to sign — it never leaves your server.

## Payment operations

```python
getpayin.payments.void(invoice_id=123)
getpayin.payments.settle(invoice_id=123, amount="50.00")
getpayin.payments.reverse_authorization(invoice_id=123)

status = getpayin.payments.check_status(invoice_id=123)
# PaymentResult(invoice_id=123, paid_status='PAID', auth_code='...')

# Refunds are idempotent when you pass an idempotency key, so they are safe to retry:
refund = getpayin.payments.refund(
    invoice_id=123, amount="10.50", idempotency_key="refund-order-1234"
)
# RefundResult(..., refund_amount=10.5)
```

`refund_amount` is in major units, exactly as the server sends it (`10.5` for a
refund of `"10.50"`); it is never rounded or cut. `settle`, `void` and
`reverse_authorization` take no idempotency key and are never retried: the API
does not read one on those calls, so a replay after a lost answer could act
twice. If the answer to a settle is lost, call `check_status` before you capture
again. `check_status` returns the invoice status, not a refund total, so confirm
what was refunded against your own refund records.

## Card tokenization

Cards are saved on GetPayIn's hosted page, so the card number never reaches your
server. Open a tokenization, send the payer to its address, and take the card
token from the `card_token.created` webhook:

```python
tokenization = getpayin.cards.create_tokenization(
    first_name="Jane",
    last_name="Doe",
    email="jane@example.com",
    external_reference="customer-42-card",  # your id; makes a retry of your own safe
    redirection_url="https://shop.example.com/cards/return",
    webhook_url="https://shop.example.com/webhooks/getpayin",
)

# Send the payer here before tokenization.expires_at:
print(tokenization.tokenization_url, tokenization.status)  # 'pending'
```

On the page the card is authorized for one unit of your currency (set `currency`
to change it) to prove it is live, and the hold is released straight away: the
payer is not charged. Then:

- **The signed `card_token.created` webhook is the delivery to trust.** A run that
  cannot store the card raises `card_token.failed` instead.
- Never save a card from the return link alone: take it from the webhook.
- A repeated call with the same `external_reference` returns the run already
  opened, or the card it produced (`status == "completed"`, `card_token` set),
  rather than putting a second hold on the payer.
- The call is refused with `403` when card saving is not enabled for your
  account, and the SDK does not retry it on its own.

> **Upgrading from 0.2 or earlier:** `cards.tokenize`, which sent a card number from your
> server, is removed. The endpoint it called no longer exists, so every call
> failed. Use `cards.create_tokenization` as above.

Then charge the saved card, and revoke it when you are done with it:

```python
getpayin.cards.charge(
    card_token="CRD-9a07",  # from the card_token.created webhook
    initiator="merchant",
    currency="USD",
    price="100.00",
    product="Monthly rebill",
    idempotency_key="rebill-2026-12-cust-42",
)

getpayin.cards.revoke(card_token="CRD-9a07")
```

The cardholder name and the billing address are optional: left out, the charge
uses the customer stored with the card. When the payer is present, pass `cvv` (3
or 4 digits, sent for this one charge and never stored) and what you know of
their device: `customer_ip`, `user_agent` and `device_fingerprint_id`. For `US`
and `CA` billing addresses, also pass the state fields the API requires:
`us_state` + `postal_code` (US) or `canada_state` + `postal_code` (CA). `country`
is trimmed and upper-cased before signing, so `us` and `US` are the same country.

The answer's `amount` is the invoice total in hundredths of the currency's major
unit (the `price` you send times 100, or the total of the `items`), for every
currency. On `cards.charge` and `cards.complete_authentication` it includes any
fees your account passes on to the customer. The SDK returns it as the server
sent it and converts nothing.

### 3-D Secure on a stored card

Ask for 3-D Secure when the payer is present. Four steps:

```python
# 1. Profile the payer's device. Nothing is charged.
setup = getpayin.cards.setup_authentication(card_token="CRD-9a07")
# In the payer's browser: load setup.device_data_collection_url with setup.access_token.

# 2. Charge, passing the reference id and where the issuer returns the payer.
charge = getpayin.cards.charge(
    card_token="CRD-9a07",
    initiator="customer",
    currency="USD",
    price="100.00",
    product="Order #4120",
    authentication_reference_id=setup.reference_id,
    authentication_return_url="https://shop.example.com/3ds/return",
    authentication_challenge="preference",  # or "mandate"; optional
)

if charge.requires_authentication:
    # 3. Nothing was charged and nothing was declined: the issuer wants the payer.
    #    Post charge.access_token to charge.step_up_url in the payer's browser.
    #    When the payer comes back to your return URL:
    paid = getpayin.cards.complete_authentication(
        card_token="CRD-9a07",
        invoice_id=charge.invoice_id,
        authentication_transaction_id=charge.authentication_transaction_id,
    )
    # 4. paid.paid_status; paid.amount is the invoice total in hundredths of the major unit
else:
    pass  # The issuer did not challenge: the card was charged.
```

`authentication_reference_id` comes from `setup_authentication`, and it and
`authentication_return_url` go together (the SDK raises `GetpayinValidationError`
when only one is set). A charge that sends neither never asks for 3-D Secure.

The issuer's answer is a result, not an error: a charge that waits for the payer
returns a `ChargeTokenAuthenticationRequired` (`requires_authentication` is
`True`) only for a 202 whose body carries `success: false`, the status
`requires_authentication` and all five details of the step (`invoice_id`,
`card_token`, `step_up_url`, `access_token` and `authentication_transaction_id`).
Any other charge returns a `ChargeTokenResult` (`requires_authentication` is
`False`). A step that lacks one of its five details, an answer that carries the
status `requires_authentication` in any other form, and any other 202 raise
`GetpayinChargeUnconfirmedError`; so does any 202 on `cards.complete_authentication`
and `vcc.charge`. A charge the
issuer declines, or an authentication that fails, raises `GetpayinApiError` with
status `422` and the gateway's reason in `message`; it carries no invoice id, and
`error.raw["reason_code"]` has the code. `charge` is retried only when you pass an
`idempotency_key`, which the API honors on this call; `complete_authentication` is
never retried.

### Card data and PCI

The hosted checkout (`invoices.create`) and hosted tokenization keep card data off
your servers. `vcc.charge` is different: it takes the card number, expiry and
security code in the call itself, so card data passes through your server and your
PCI obligations are those of a merchant that handles it. Confirm with your
acquirer before you use it, and never log the request.

The `vcc.charge` answer's `amount` is the invoice total in hundredths of the
currency's major unit (the `price` you send times 100, or the total of the
`items`), for every currency. It does not include fees passed on to the
customer. The SDK returns it as the server sent it and converts nothing.

### Keeping the card on a payment the payer is already making

Pass `tokenize=True` to `invoices.create` and one checkout does both: one
authorization, the sale stands, and the card is saved from it. `tokenize` is not
part of the signature. The result carries a `tokenization_id`, and the card itself
arrives on the `card_token.created` webhook. The payer's "save my card" consent
governs the card, not the sale: unticked, the payment still completes and no card
is kept. Requires card saving to be enabled for your account (403 otherwise). With
`mode="fields"`, pass `tokenization_consent_text`, the exact wording you showed
the payer.

## Products

Save the things you sell, then charge them by id with `items`. Every call is
signed with the version 2 signature, which the SDK always sends.

```python
beans = getpayin.products.create(
    name="Coffee beans 1 kg",
    price=12345,  # an integer in hundredths of the major unit: 123.45. Never a decimal.
    currency="USD",
    description="Whole beans",
    unit="Box",  # the name of one of your units, in any case
    images=["https://cdn.example.com/beans.png"],  # up to 8 HTTPS URLs
    external_reference="sku-1001",  # your own id, unique among your products
)

page = getpayin.products.list(page=1, search="coffee")
# page.data: list of Product, page.meta: PageMeta(current_page, last_page, per_page, total)

one = getpayin.products.retrieve(beans.id)
getpayin.products.update(beans.id, price=11900, description="")  # "" clears
getpayin.products.delete(beans.id)
```

A page holds 20 products, oldest first. `search` matches part of the name and
`external_reference` matches exactly. `update` takes any of the create fields (at
least one); a field left out keeps its value, an empty string clears
`description`, `unit` or `external_reference`, and a list of `images` replaces the
whole list (`images=[]` clears it).

Statistics, with `from_` and `to` as `YYYY-MM-DD` strings or `date`s (a
`datetime` with a time zone is read as its UTC day), and `granularity` (`"day"`,
`"week"` or `"month"`, which needs both days, at most 366 days apart) to add a
`series`:

```python
getpayin.products.stats(from_="2026-05-01", to="2026-05-31", granularity="week")
# ProductsStats(range, products, added, series)

getpayin.products.retrieve_stats(beans.id, from_="2026-05-01", to="2026-05-31")
# ProductStats(range, pay_requests, quantity_sold, revenue, first_sold_at, last_sold_at, series)

getpayin.products.top(limit=5)  # limit 1 to 10
# TopProducts(range, limit, products=[TopProductEntry(product, quantity_sold, revenue)])
```

Money is a list of `Money(currency, amount)` in minor units, one entry per
currency, never summed across currencies. `quantity_sold` can have decimals.

Errors are typed: a product that is not yours or does not exist raises
`GetpayinNotFoundError` (404); a delete while a pay request or estimate still uses
the product raises `GetpayinConflictError` (409), and its `message` says why; a
rejected field, or an `external_reference` another product already has, raises
`GetpayinApiError` with status 422 and the field in `errors`. A blank id is
refused before it can address the whole collection.

## Customers

The same surface for the people who pay you.

```python
customer = getpayin.customers.create(
    first_name="John",
    last_name="Doe",  # names hold letters and spaces only
    email="john.doe@example.com",  # unique among your customers, deleted ones included
    phone="+201000000000",
    currency="EGP",  # defaults to your account currency
    external_reference="crm-42",
)

getpayin.customers.list(search="john", external_reference="crm-42")
getpayin.customers.retrieve(customer.id)
getpayin.customers.update(customer.id, phone="")
getpayin.customers.delete(customer.id)  # 409 while the customer has pay requests

getpayin.customers.stats(from_="2026-01-01", to="2026-12-31", granularity="month")
getpayin.customers.retrieve_stats(customer.id)
getpayin.customers.top()
```

Pass `customer.id` as `customer_id` to `invoices.create` to start a payment for
the customer. The customer needs a first name, a last name and an email for that;
add them with `customers.update` first, or `invoices.create` is refused with a 422
under `customer_id`.

### Creating safely

`products.create` and `customers.create` take an `idempotency_key`. The same key
with the same request returns the first record, so a retry never makes a second
one. A reused key with a different request is always refused with 422 under
`idempotency_key` (`GetpayinIdempotencyKeyError`). If you pass no key, the SDK
makes one for the call and sends the same key on every retry after a timeout or a
5xx, so these two calls are retried safely without any work from you. Update and
delete take no key and are not retried.

## Recurring mandates

```python
mandate = getpayin.recurring.create(
    first_name="Sam", last_name="Doe", email="sam@example.com",
    order_title="Gold subscription",
    order_amount="250.00", currency="USD",
    cadence_interval="month", cadence_count=1, total_cycles=12,
    consent_text="I authorise recurring monthly charges.",
    idempotency_key="sub-signup-42",
)

getpayin.recurring.status(mandate.mandate_id)
getpayin.recurring.pause(mandate.mandate_id)
getpayin.recurring.resume(mandate.mandate_id)
getpayin.recurring.cancel(mandate.mandate_id)

# An installment plan: let the payer pay ahead ("next" installment or "remaining").
early = getpayin.recurring.pay_early(mandate.mandate_id, "remaining")
# Send the payer to early.checkout_url
```

`pay_early` signs only the mandate id (the intent travels beside the signature),
is refused with 403 when installments are not enabled for the account and with 422
when the mandate is not an installment plan, and is never retried.

## Idempotency

Retrying a write after a network error or timeout risks performing it twice. To
make that safe, pass an `idempotency_key`: the SDK sends it as the
`Idempotency-Key` header. Keys are scoped per integration and capped at 64
characters of printable ASCII, with no space at either end; the SDK refuses any
other key with `GetpayinValidationError` before anything is sent. A blank key
counts as no key.

Only these calls honor the header, so only on these does a key make a retry safe,
and only these send it: `invoices.create`, `vcc.charge`, `cards.charge`,
`payments.refund`, `recurring.create`, `products.create` and `customers.create`.
`payments.settle`, `void` and `reverse_authorization`, `cards.create_tokenization`,
`setup_authentication`, `complete_authentication` and `revoke`, the mandate actions
and `recurring.pay_early` take no key and are never retried.

What a reused key does depends on the call:

| Call                                                       | Same key, same request               | Same key, different request                                                                                                                        |
| ---------------------------------------------------------- | ------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| `invoices.create`, `vcc.charge`, `cards.charge` (payments) | the first payment, not charged again | **depends on the integration:** a newer integration refuses it with `422` under `idempotency_key`; an older one gets the first payment back anyway |
| `payments.refund`, `recurring.create`                      | the first result                     | refused with `409`                                                                                                                                 |
| `products.create`, `customers.create`                      | the first record                     | always refused with `422` under `idempotency_key`; the SDK makes a key when you pass none                                                          |

Because an older integration returns the first payment for a reused key, **send a
new key for every new payment** whichever kind of integration you have.

```python
getpayin.vcc.charge(..., idempotency_key="vcc-order-1234")
getpayin.cards.charge(..., idempotency_key="tok-order-1234")
getpayin.invoices.create(..., idempotency_key="order-1234")
```

The refusals are typed, and every one is still a `GetpayinApiError`:

```python
from getpayin import GetpayinIdempotencyKeyError

try:
    getpayin.invoices.create(**order, idempotency_key=key)
except GetpayinIdempotencyKeyError as error:
    ...  # the key was used for a different request (422): use a new key.
    # error.message is the server's sentence.
```

A `cards.charge` or `vcc.charge` that is sent again after a timeout can be answered
`422` with "This charge was already submitted with the same idempotency key." and
no field errors. A `vcc.charge` with no key that repeats the same card, amount,
currency and purpose shortly after an earlier one gets it too. The SDK raises it as
`GetpayinChargeAlreadySubmittedError`. It is not a decline: the first attempt was
recorded and may still be running or waiting for the payer. Treat the outcome as
unknown, and check the payment against your own records or wait for its webhook
before you charge again. The SDK never retries it, and a new charge needs a new
key.

A `vcc.charge` answered `422` with `unconfirmed: true` is raised as
`GetpayinChargeUnconfirmedError`. It means the bank never answered, or an earlier
attempt for the same card and amount is still unanswered, so the card may already
be charged. It is not a decline: treat the outcome as unknown and check your
records or the webhook before you charge again. The SDK never retries it.

## Verifying webhooks

Pass the **raw request body** (a string or bytes) or the parsed dict to `verify`.
Every delivery carries two signatures, and `verify` checks the stronger one:

- `signature_v2` signs every field by name, **together with the event name**. It is
  checked whenever it is present, and a mismatch is never retried against the
  older signature.
- `signature` (version 1) does not cover the event name. A delivery with no
  `signature_v2` is refused by default. Pass `require_signature_v2=False` to accept
  one: it is then checked against version 1, and only against the exact shape the
  server sends (`success` is `0` or `1`, `invoice_id` is a whole number,
  `invoice_status` is one of the known statuses).

A body that is not JSON, is not a JSON object, is not UTF-8 or is nested too deeply
makes `verify` raise `GetpayinSignatureError`, and `is_valid` return `False`.

```python
from flask import Flask, request, abort
from getpayin import GetpayinClient, GetpayinSignatureError

getpayin = GetpayinClient(public_token=..., hash_token=...)
app = Flask(__name__)

@app.post("/webhooks/getpayin")
def webhook():
    try:
        event = getpayin.webhooks.verify(request.get_data())
    except GetpayinSignatureError:
        abort(400)
    # event.event, event.invoice_id, event.success, event.external_reference, ...
    return "", 200
```

`verify` and `is_valid` require `signature_v2` by default, so every delivery you
accept has its event name authenticated. Pass `require_signature_v2=False` only if
your integration does not send `signature_v2`.

What you can rely on in the result:

- `event.signature_version` is `2` or `1`. At **version 2**, every field the
  signature covers is verified, `event` included.
- At **version 1** (only with `require_signature_v2=False`), only `success`, `invoice_id` and `invoice_status` are verified.
  `event` and `message` are `None`; the name and text the payload claims are on
  `unverified_event` and `unverified_message`. Everything else stays on `raw` and
  is not authenticated.
- `event_triggered_at`, `timezone`, `auth_code`, `refund_amount` and
  `refund_currency` are delivered **outside both signatures**. Use them as
  information, not as something the signature vouches for. For a refund, confirm
  the amount against your own refund records; `payments.check_status` returns no
  refund total.

> GetPayIn webhook signatures carry no timestamp, so verification does not protect
> against replay. Pair it with your own idempotency keyed on `invoice_id` and
> `event`. Two partial refunds of one invoice arrive as two `invoice.refunded`
> deliveries, so do not drop the second one as a repeat.

## Return links

After paying, the payer is sent back to your `redirection_url` (or, for a mobile
app integration, to your app's return link) with the outcome on the address.
`return_links.verify` checks it the same way as a webhook.

The `redirection_url` you register for a payment must not contain a `#fragment`.
The result parameters are added to it as a query string, and a fragment would hide
them from your server. A `#fragment` never reaches your server, so a link your
server received has none, and the verifier refuses a string or bytes that contains
a raw `#`. For a mobile app, pass your server the query string of the return link,
not the whole deep link: the return scheme you register must not contain a
`#fragment` either, or the result parameters end up inside it. If a return scheme
has a query of its own, it must percent-encode `?`, `#` and `;` (as `%3F`, `%23`
and `%3B`).

```python
link = getpayin.return_links.verify(
    request.args,  # Flask: the parsed query your framework built
    context="redirect",  # "app_return" for a mobile app's return link
    expected_state=session["return_state"],  # the return_state you sent
    # require_signature_v2=False,  # only if your integration does not send signature_v2
)

link.success  # bool
link.invoice_id
link.external_reference  # signed, when you sent one
```

Before you act on a link, compare `link.invoice_id` with the invoice you created for
this order. `state` against `expected_state` is your own check of the link, and
`expected_state` makes it for you. `link.unverified_auth_code` and
`link.unverified_card_token` come from the address as it arrived and are not
covered by the signature: take a card token from the `card_token.created` webhook.

`verify` takes the full address, its query string (text or bytes), a `urlsplit` or
`urlparse` result, or the parameters as a mapping (a plain dict, the `parse_qs`
shape, a Django `QueryDict`, a Starlette `QueryParams` or a Werkzeug `MultiDict`).
On a server, pass the parsed query object your framework built, so the SDK reads
the same values your code does:

- Flask: `request.args`
- Django: `request.GET`
- Starlette and FastAPI: `request.query_params`

Then act only on the fields of the returned `link` (and `link.raw` for a parameter
you added yourself), never on the request parameters, so the values you act on are
the values that were checked. Hand the SDK a raw string only for a link your own
app received, such as a mobile app's deep link.

How the string is read:

- A string is read as an address when it starts with `scheme://` or `/`: the query
  is what follows its first `?`. Any other string is a bare query, read whole, and
  one leading `?` (the form of a browser's `location.search`) is allowed. A second
  `?` is refused, and so are `#` and `;`. A value that holds `://` does not make a
  bare query an address.
- It is split on `&` only and decoded like `urllib.parse.parse_qsl`: `+` and `%20`
  both mean a space. A raw `;` anywhere in the query is refused. GetPayIn writes
  every `;` as `%3B`, and older Python interpreters may also split on `;`, so refusing it
  keeps every Python version and framework reading the same values.
- A parameter the verifier reads (`success`, `invoice_id`, `invoice_status`,
  `message`, `external_reference`, `signature`, `signature_v2` and `state`)
  must appear once and be text or a whole number. A repeated one, or a list of two values, is refused rather than resolved to one of
  them. Your own parameters on the address are ignored.

`success`, `invoice_id`, `invoice_status`, `message` and `external_reference` are
signed, and verified under `signature_v2`. Under version 1 only `success`,
`invoice_id` and `invoice_status` are: `message` is `None` and the text the link
claims is on `unverified_message`. `state` is returned unsigned for your own check:
`expected_state` makes that check for you. Other fields on the link are not
verified, so act on the webhook for anything beyond the outcome. A link that carries `signature_v2` must verify under it. A
return link that carries none is refused by default, as with `webhooks.verify`; pass `require_signature_v2=False` to accept a
version 1 link.

To skip the `state` check, leave `expected_state` out. Passing it as `None` or as an
empty string is refused, because it usually means the state you stored was lost.

A payer controls their own browser, so treat the webhook as the record of the
payment and the return link as what to show them.

## Error handling

Every failure is a subclass of `GetpayinError`:

| Error                                 | When                                                                                                                                                                                                                                                                                                         |
| ------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `GetpayinConfigError`                 | Invalid client configuration (missing tokens, non-positive timeout).                                                                                                                                                                                                                                         |
| `GetpayinApiError`                    | The API returned an error, or a call that cannot move money got a 2xx status with a body that does not hold what it needs (`status` is the real status). That covers every read and every non-money write (`invoices.create`, the `recurring` calls, `cards.create_tokenization`, `cards.setup_authentication`, and the product and customer writes): the body must be a JSON object holding a `data` object, or for a list a `data` list and a `meta` object. `cards.revoke` is the exception: its success answer is `{"success": true, "message": ...}` with no `data`, and a body that is not a JSON object with `success` true is the error. Carries `status`, `errors`, `raw`, `retry_after_seconds`, and the `is_not_found` (404), `is_idempotency_conflict` (409), `is_idempotency_key_rejected` (422 under `idempotency_key`), `is_rate_limited` (429) and `is_forbidden` (403) flags. `message` is the server's own explanation. |
| `GetpayinNotFoundError`               | A `GetpayinApiError` for 404.                                                                                                                                                                                                                                                                                |
| `GetpayinConflictError`               | A `GetpayinApiError` for 409: a refund or recurring request reused with different terms, or a delete of something still in use.                                                                                                                                                                              |
| `GetpayinIdempotencyKeyError`         | A `GetpayinApiError` for 422 under `idempotency_key`: the key was used for a different request. Send a new key.                                                                                                                                                                                              |
| `GetpayinChargeAlreadySubmittedError` | A `GetpayinOutcomeUnknownError` for the 422 "This charge was already submitted with the same idempotency key.": the first attempt was recorded and its outcome is unknown. Check your records or the webhook before charging again.                                                                                     |
| `GetpayinOutcomeUnknownError`         | A `GetpayinApiError` for a call that may have taken effect with no answer you can trust: a `payments.settle`, `payments.void`, `payments.reverse_authorization` or `payments.refund` that got a 2xx status with a body that is not a JSON object holding a `data` object, that is a `{"success": false}` envelope, or that holds a `data` object without `invoice_id` or `paid_status`, or with `null` for one (`status` is the real status), and the parent of `GetpayinChargeAlreadySubmittedError` and `GetpayinChargeUnconfirmedError`. Call `payments.check_status` or wait for the webhook before you try again. Nothing in this family is ever retried. |
| `GetpayinChargeUnconfirmedError`      | A `GetpayinOutcomeUnknownError` for a `vcc.charge` 422 with `unconfirmed: true` (the bank did not answer, or an earlier attempt for the same card and amount is still unanswered), or for a `cards.charge`, `cards.complete_authentication` or `vcc.charge` that got a 2xx status with a body that is not a JSON object holding a `data` object, is a `{"success": false}` envelope (only the 202 `requires_authentication` step of `cards.charge`, with all five of its details, is returned, not raised), or holds a `data` object without `invoice_id`, `invoice_number`, `amount`, `currency` or `paid_status` (and `card_token`, except for `vcc.charge`) or holding `null` for one, or for a charge that got a 2xx status with a `data` object but without `success: true` (a 202 that is not the `requires_authentication` step is one, and so is any 202 on `cards.complete_authentication` or `vcc.charge`, and a step that lacks one of its five details). `status` is the real status in each case. The card may already be charged. It is not a decline. Check your records or the webhook before charging again.                      |
| `GetpayinValidationError`             | Raised before sending when the parameters cannot make a valid call (an idempotency key over 64 characters or not printable ASCII, a US or CA address without its state or postal code, a missing payer field, bad `items`, a product price that is not an integer). Carries `field`.                                                                              |
| `GetpayinSignatureError`              | A webhook or return link signature did not verify.                                                                                                                                                                                                                                                           |
| `GetpayinConnectionError`             | Any transport failure after the request was sent: a network error, a lost connection, a TLS error or a timeout, or a body cut off before its end (no usable HTTP response). For a call the SDK never retries, a connection error means the outcome is unknown: check before you try again.                                                                                                                                                                    |

Catching `GetpayinOutcomeUnknownError` does not cover every write whose outcome is
unknown. A `GetpayinConnectionError` (a timeout, or a body cut off) on a write the
SDK did not retry, and a 5xx such as 502 or 504 on a write that was sent once
(`payments.settle`, `payments.void`, `payments.reverse_authorization`, a charge or
refund without a key, or a keyed call whose retries ran out), may also have been
applied. After either on a write, call `payments.check_status` or wait for the
webhook before you send it again, unless you resend a keyed call with the same key.

```python
from getpayin import GetpayinApiError

try:
    getpayin.payments.refund(invoice_id=123, amount="10.00")
except GetpayinApiError as error:
    if error.is_idempotency_conflict:
        ...  # 409: this refund key was already used with a different amount
```

## Retries and rate limiting

Every integration endpoint is rate limited server-side, so 429s are an expected
condition under burst traffic. The SDK retries transient failures (**429, 5xx,
connection errors, and timeouts**) with exponential backoff and full jitter,
honoring the server's `Retry-After` header when present.

**A request is only ever replayed when replaying it cannot double-charge:**

| Replayed                                                                                                                      | Not replayed                                                                                                |
| ----------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| All GETs (`recurring.status`, every product and customer read)                                                                | `vcc.charge`, `cards.charge`, `invoices.create` without a key                                               |
| `payments.check_status` (a pure read, no key needed)                                                                          | `recurring.create`, `payments.refund` without a key                                                         |
| `invoices.create`, `vcc.charge`, `cards.charge`, `payments.refund`, `recurring.create`, when you pass an `idempotency_key`    | `payments.settle`, `payments.void`, `payments.reverse_authorization`, which take no key                     |
| `products.create`, `customers.create` (the SDK makes a key)                                                                   | `cards.create_tokenization`, `cards.setup_authentication`, `cards.complete_authentication`, `cards.revoke`  |
|                                                                                                                               | `recurring.cancel` / `pause` / `resume` / `pay_early`                                                       |
|                                                                                                                               | `products` and `customers` `update` and `delete`                                                            |
|                                                                                                                               | a charge answered "already submitted" or "unconfirmed": the outcome is unknown                              |

So to make a refund safely retryable, pass an idempotency key. Otherwise a failed
refund surfaces immediately and is yours to handle. Tune or disable retries per
client with `max_retries` (set `0` to turn them off). `timeout` applies to **each
attempt**, so worst-case wall time is roughly `(max_retries + 1) × timeout` plus
backoff. For requests the SDK will not replay, `GetpayinApiError.retry_after_seconds`
exposes the server's backoff hint.

## Amounts and precision

Signatures are computed over the exact bytes sent on the wire. To avoid any
floating-point ambiguity, **pass monetary amounts as strings** (e.g. `"10.50"`).
Numbers are accepted and written in plain decimal notation (never with an
exponent), but strings give you full control.

Some money is an integer in hundredths of the major unit instead. A product
`price` is one (`12345` is 123.45) and so is each price in `items`; the SDK
refuses a float, a string or a boolean for a product `price`. Money in
statistics and in `recurring.pay_early` is in minor units.

The `amount` of a `cards.charge`, `cards.complete_authentication` or `vcc.charge`
answer is an integer: the invoice total in hundredths of the currency's major unit
(the `price` you send times 100, or the total of the `items`), for every
currency. On `cards.charge` and `cards.complete_authentication` it includes any
fees your account passes on to the customer, and on `vcc.charge` it does not. `refund_amount` is in major units,
as the server sends it.

## Custom transport

The default transport uses the standard library. Inject any callable matching
`getpayin.Transport` — for a proxy-aware or connection-pooled HTTP client, or a
mock in tests:

```python
def transport(method, url, headers, body, timeout):
    resp = requests.request(method, url, headers=headers, data=body, timeout=timeout)
    return getpayin.HttpResponse(status=resp.status_code, text=resp.text, headers=dict(resp.headers))

getpayin = GetpayinClient(public_token=..., hash_token=..., transport=transport)
```

## API reference

The full HTTP API — endpoints, fields, error codes, and test cards — is
documented in the GetPayIn API reference:
<https://pay.getpayin.com/docs/payment_integration/index.html>

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) — in particular the note on signed-field
ordering, which is the one thing that must stay in lockstep with the server.

Security issues: see [SECURITY.md](SECURITY.md). Please do not open a public issue
for a vulnerability.

## License

MIT
