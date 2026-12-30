# Changelog

All notable changes to this project are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.4.0] - 2026-12-25

Version 0.3.0 was never tagged or released from this repository, so 0.4.0 also
carries the 0.3.0 changes listed below it.

### Breaking

- `cards.tokenize` is removed, with `TokenizeCardResult` and `CardInfo`. It posted a card number to `tokens/card`, an endpoint that no longer exists, so every call failed. Use `cards.create_tokenization`, which opens a hosted tokenization: the payer enters the card on the hosted page, so no card data reaches your server.
- `WebhookEvent.event` is `None` when only the version 1 signature vouched for the payload, because version 1 does not cover the event name. The name the payload claims is on `unverified_event`. At version 1 only `success`, `invoice_id` and `invoice_status` are exposed as verified: `message` is `None` on `WebhookEvent` and `VerifiedReturnLink` and the text the payload claims is on `unverified_message`; the rest stay on `raw`. Read `signature_version` to tell the two apart. `WebhookEvent` has a new required `signature_version`, and `event` is now optional, so code that builds one by hand must change.
- `webhooks.verify` and `webhooks.is_valid` now require `signature_v2` by default, so a delivery that carries only the version 1 `signature` is refused. Pass `require_signature_v2=False` to accept version 1. A body that is not JSON, not a JSON object, not UTF-8 or nested too deeply now raises `GetpayinSignatureError` from `verify` (it was `GetpayinError`), and `is_valid` returns `False`.
- `VerifiedReturnLink.card_token` and `VerifiedReturnLink.auth_code` are renamed `unverified_card_token` and `unverified_auth_code`, because the signature does not cover them. Change any code that reads the old names.
- A charge the issuer holds for the payer to authenticate (HTTP 202) used to be raised as a `GetpayinApiError`. `cards.charge` now returns it as `ChargeTokenAuthenticationRequired`, and `ChargeTokenResult` has a new `requires_authentication` that is always `False`, so the two can be told apart. The return type of `cards.charge` is now `ChargeTokenResult | ChargeTokenAuthenticationRequired`: narrow it with `isinstance` or on `requires_authentication` before you read `invoice_number`.
- A 404, a 409 and a 422 under `idempotency_key` are now raised as `GetpayinNotFoundError`, `GetpayinConflictError` and `GetpayinIdempotencyKeyError`. All are still `GetpayinApiError`, so `except GetpayinApiError` still holds; code that compares `type(error)` must change.
- A 422 with the message "This charge was already submitted with the same idempotency key." and no field errors is now raised as `GetpayinChargeAlreadySubmittedError`.
- An idempotency key with a space at either end, a tab or other control character, or a non-ASCII character is now refused with `GetpayinValidationError` before anything is sent. A key over 64 characters is refused the same way. Version 0.3.0 sent any non-empty key.
- The message of a 422 about the idempotency key is now the field error the server gives for `idempotency_key`, not the general message.
- `payments.settle`, `payments.void` and `payments.reverse_authorization` no longer take an `idempotency_key`: the API ignores it on those calls. A call that passes one now raises `TypeError`.
- `invoices.create`, `cards.charge` and `vcc.charge` now raise `GetpayinValidationError` before sending when a field the server requires is missing (the payer fields without `customer_id`, the order or price fields without `items`) or one it refuses is present with `items`. They used to send the call and fail with a 422.
- `invoices.create` raises `GetpayinValidationError` when `external_reference` is not a string.
- `webhooks.verify` and `webhooks.is_valid` raise `GetpayinValidationError` when you pass an empty `hash_token`, instead of verifying against an empty key.
- A billing `country` is trimmed and upper-cased before it is signed and sent, as GetPayIn reads it.

### Fixed

- `customers`, `products` and `recurring` calls refuse an id that is `.` or `..` with `GetpayinValidationError` before anything is sent.
- `ChargeTokenResult.amount` and `VccChargeResult.amount` are typed `int`, and their unit is now documented: the answer's `amount` is the invoice total in hundredths of the currency's major unit (the `price` you send times 100, or the total of the `items`), for every currency; on `cards.charge` and `cards.complete_authentication` it includes any fees your account passes on to the customer, and on `vcc.charge` it does not. The SDK returns it as the server sent it and converts nothing.
- A 2xx answer whose body is not a JSON object holding a `data` object, or is a `{"success": false}` envelope, no longer looks like a decline on a charge or a settle, void, reversal or refund, and no longer ends in a `TypeError` or `KeyError` from the SDK reading it. `cards.charge`, `cards.complete_authentication` and `vcc.charge` raise `GetpayinChargeUnconfirmedError` with the real status. `payments.settle`, `payments.void`, `payments.reverse_authorization` and `payments.refund` raise the new `GetpayinOutcomeUnknownError`. Every non-money call (a read, and a non-money write such as `invoices.create`, the `recurring` calls, token init and setup, and the product and customer writes) raises a plain `GetpayinApiError` for the same body; for a list the rule is a `data` list plus a `meta` object. `cards.revoke` is the exception: its success answer is `{"success": true, "message": ...}` with no `data`, and it raises only for a body that is not a JSON object with `success` true. The only `success: false` answer with a 2xx status that is returned is the 202 `requires_authentication` step of `cards.charge`, and only with all five of its details. A non-2xx `success: false` answer is unchanged. A `cards.charge`, `cards.complete_authentication` or `vcc.charge` answered 200 or 201 with a `data` object but without `success: true` raises `GetpayinChargeUnconfirmedError` with the real status, and so does a `cards.charge` 202 that is not the `requires_authentication` step, whatever its `success` says. Any 202 on `cards.complete_authentication` or `vcc.charge` raises it too. A step that lacks one of its five details (`invoice_id`, `card_token`, `step_up_url`, `access_token`, `authentication_transaction_id`), and any answer that carries the status `requires_authentication` other than a 202 with `success: false`, raises it with the real status. The money may have moved, so check your records or the webhook before you try again. None of them is retried. `GetpayinChargeUnconfirmedError` and `GetpayinChargeAlreadySubmittedError` are now subclasses of `GetpayinOutcomeUnknownError`, and all of them are `GetpayinApiError`. On those money calls, a `data` object that lacks a field the server always sends for the call, or holds `null` for it, raises the same error with the real status instead of a `KeyError`. The fields are `invoice_id`, `invoice_number`, `amount`, `currency`, `paid_status` and `card_token` for `cards.charge` and `cards.complete_authentication`; the same without `card_token` for `vcc.charge`; and `invoice_id` and `paid_status` for `payments.settle`, `void`, `reverse_authorization` and `refund`. `auth_code` and `refund_amount` stay optional. Every other call is unchanged.
- `payments.settle`, `payments.void` and `payments.reverse_authorization` are never retried. The API does not read an `Idempotency-Key` on them, so a replay after a lost answer could act twice. A key counts as retry-safe only on `invoices.create`, `vcc.charge`, `cards.charge`, `payments.refund`, `recurring.create`, `products.create` and `customers.create`, the calls that honor it. If the answer to a settle is lost, call `payments.check_status` before you capture again.
- Webhook verification now checks `signature_v2` whenever a delivery carries it. It signs each field by name together with the event name, so the event name is now authenticated and a changed `event` is refused. A payload with `signature_v2` that does not verify is never retried against the version 1 signature.
- The version 1 webhook check now holds `success`, `invoice_id`, `invoice_status` and `message` to the shapes the server really sends.
- A webhook for an invoice created with an `external_reference` signs `external_reference` after `message` on version 1 even when it carries no subscription or card block. Verification of such a webhook used to fail.
- Text values are trimmed before they are signed and sent, the way GetPayIn trims them (white space and invisible characters such as a no-break space, zero-width space, byte order mark and the left-to-right and right-to-left marks), except `return_state`. A value with such a character at either end used to fail verification.
- A float amount is written in plain decimal notation, never with an exponent (`1e-07` is `0.0000001`).
- A blank idempotency key is no longer treated as a key: it is not sent and does not make a request retryable.
- A GET or DELETE no longer carries a JSON body or a `Content-Type`.
- The README text on idempotency now describes what the server does: a payment with a reused key returns the first payment or is refused with 422 depending on the integration, a refund or recurring request is refused with 409. The raw-card example for tokenization is replaced by the hosted one.

### Added

- A United States or Canadian address missing its state or postal code is refused before the request leaves, with `GetpayinValidationError` naming the field, instead of returning a 422 about a field the caller had no way to know was conditional.
- `GetpayinChargeAlreadySubmittedError`, a `GetpayinApiError` for the 422 "This charge was already submitted with the same idempotency key." that a `cards.charge` or `vcc.charge` gets when it is sent again after a timeout, and that a `vcc.charge` with no key that repeats the same card, amount, currency and purpose shortly after an earlier one gets too. It is not a decline: the first attempt was recorded and its outcome is unknown, so check your records or the webhook before you charge again. It is never retried.
- `GetpayinChargeUnconfirmedError`, a `GetpayinApiError` for the 422 a `vcc.charge` gets with `unconfirmed: true` (`charge_unconfirmed`): the bank never answered, or an earlier attempt for the same card and amount is still unanswered, so the card may already be charged. It is not a decline, so check your records or the webhook before you charge again. It is never retried.
- `signature_v2` on every signed request, next to the version 1 `signature`, bound to the endpoint it is for. An integration that requires version 2 now works with the SDK.
- Version 2 webhook checks: a webhook is refused when it carries a field outside the unsigned list, when a field name is not lowercase letters, digits and underscores (a name with a trailing newline included), when a value is not a scalar, or when `event`, `success`, `invoice_id`, `invoice_status` or `message` is missing.
- `return_links.verify` and `return_links.is_valid` for the browser redirect and the mobile app return link: both signatures, `external_reference` verified, `state` returned unsigned for your own check, and an optional `expected_state` check. A link without `signature_v2` is refused by default, because version 2 is the stronger check; pass `require_signature_v2=False` to accept a version 1 link. A link is refused when `success`, `invoice_id` or `invoice_status` is missing, when a parameter the verifier reads is repeated or is not text or a whole number, when the link holds a raw `#`, when the query holds a raw `?`, when a text that is not an address has text before a `?`, when the query holds a raw `;` (older Python interpreters may also split on it), and when `expected_state` is passed as `None` or empty; leave it out to skip the check. A text counts as an address only when it starts with `scheme://` or `/`; any other text is read whole as the query, so a value that holds `://` is fine. The query is split on `&` only and decoded like `parse_qsl`, so `+` and `%20` both read as a space. A string, bytes, a `urlsplit` result or a mapping (including a Django `QueryDict` or a Starlette `QueryParams`) is accepted.
- `cards.create_tokenization` for hosted tokenization, with `CreateTokenizationResult`. The currency is sent upper-cased.
- `external_reference` and `return_state` on `invoices.create`. Neither is part of the signature.
- `refund_amount`, `refund_currency` and `signature_version` on `WebhookEvent`. The refund fields and `auth_code` are delivered outside the signatures; read them as information. Each partial refund arrives as its own webhook. `payments.refund` returns `refund_amount` as the server sends it, in major units, never truncated.
- `require_signature_v2` on `webhooks.verify`, and `return_links` on `GetpayinClient`.
- `GetpayinNotFoundError` (404), `GetpayinConflictError` (409) and `GetpayinIdempotencyKeyError` (422 under `idempotency_key`), all still `GetpayinApiError`, with the server's message. `is_not_found` and `is_idempotency_key_rejected` on `GetpayinApiError`.
- `GetpayinValidationError`, raised before a request leaves the SDK when the parameters cannot make a valid call. It carries `field`, the SDK name of the offending input.
- `products` and `customers`: `list`, `create`, `retrieve`, `update`, `delete`, and the statistics calls `stats`, `retrieve_stats` and `top`, with typed requests and results (including the list `meta`, money per currency in minor units and the series). They are signed with version 2 only. GET and DELETE carry the token and signature in the query string, percent-encoded; POST and PATCH carry them in the JSON body. `price` is an integer in hundredths of the major unit and anything else is refused; `images` sign one line per URL by position and an empty list signs as an empty line. 404 raises `GetpayinNotFoundError`, a delete of a record in use raises `GetpayinConflictError`, and a rejected field is a 422 `GetpayinApiError`. A blank id is refused before it can address the whole collection.
- `products.create` and `customers.create` accept an `idempotency_key`. When you pass none, the SDK makes one for the call and sends the same key on every retry after a timeout or a 5xx, so a create is retried without making a second record. A reused key with a different request raises `GetpayinIdempotencyKeyError`.
- `customer_id` on `invoices.create`: `first_name`, `last_name` and `email` become optional, and stay required without it. A blank value is not sent and not signed. In version 1 it signs last, after `order_details`.
- `items` (1 to 50 saved products, each with a whole `quantity` from 1 to 10000) on `invoices.create`, `cards.charge` and `vcc.charge`. They replace `order_title`, `order_amount` and `currency` (or `price`, `product` and `currency`, or `price` and `product`), and sign after every other field in both signature versions, one product id and one quantity per entry.
- `installments_enabled`, `installments`, `tokenize`, `tokenization_consent_text` and `mode` on `invoices.create` (unsigned), checked against GetPayIn's rules, and `external_reference`, `tokenization_id` and `fields` on the result.
- `cards.charge` signs and sends `cvv`, `customer_ip`, `user_agent`, `device_fingerprint_id`, `authentication_return_url`, `authentication_challenge` and `authentication_reference_id`, in the server's order. The cardholder name and the billing address are optional.
- `cards.setup_authentication` and `cards.complete_authentication`, the first and last steps of a 3-D Secure charge, and `ChargeTokenAuthenticationRequired`, the result of a charge that waits for the payer (HTTP 202), which is returned and no longer raised.
- `recurring.pay_early(mandate_id, intent)` opens a checkout for the next installment or for everything still due. Only the mandate id is signed.
- Golden vectors published by GetPayIn (`tests/golden-signatures-v2.json`) for every request, webhook and return link, in both signature versions.

## [0.3.0] - 2026-11-18

### Fixed

- `webhooks.verify()` now accepts `card_token.created` and `card_token.failed`. Both carry the
  tokenisation and the card it produced, and GetPayIn signs all of those fields; this SDK signed
  none of them, so every card-token webhook failed verification. Both events are on by default for
  every integration, so any integrator saving cards was receiving webhooks it could not verify.

### Added

- `CARD_TOKEN_CREATED` and `CARD_TOKEN_FAILED` on `WebhookEventType`.
- The saved card on `WebhookEvent`: `tokenization_id`, `card_token`, `card_brand`, `card_last4`,
  `card_exp_month` and `card_exp_year`.

## [0.2.0]

### Added

- Optional `iframe` parameter on `invoices.create` to request an embedded /
  iframe checkout. Like `payment_mode`, it is sent in the request body but
  excluded from the HMAC signature.

## [0.1.0]

### Added

- Initial release: checkouts (`invoices.create`), payment operations
  (`payments.void` / `refund` / `settle` / `reverse_authorization` /
  `check_status`), server-to-server card charges (`vcc.charge`), card
  tokenization (`cards.tokenize` / `charge` / `revoke`), recurring mandates
  (`recurring.create` / `status` / `cancel` / `pause` / `resume`), and webhook
  signature verification (`webhooks.verify` / `is_valid`).
- Order-sensitive HMAC-SHA256 request signing, proven byte-identical to GetPayIn
  and the JS SDK by a shared golden-signature fixture.
- Retry with exponential backoff and full jitter for transient failures (429,
  5xx, connection errors, timeouts), honoring `Retry-After`. Only replay-safe
  requests are retried — GETs, calls carrying an `Idempotency-Key`, and pure
  reads such as `payments.check_status`. Charges are never replayed.
- Typed exception hierarchy (`GetpayinApiError` with `is_idempotency_conflict` /
  `is_rate_limited` / `is_forbidden` and `retry_after_seconds`).
- Zero runtime dependencies (standard-library transport); custom transport
  injection for proxies, pooling, or tests.
- `User-Agent: getpayin-python/<version> python/<version>` on every request.
- PEP 561 typed (`py.typed`).
