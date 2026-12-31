"""Shared plumbing for the resource namespaces."""

from __future__ import annotations

from typing import Any, Mapping, Optional, Sequence

from .._field_orders import EndpointSpec
from .._sign_request import build_signed_body
from ..config import ResolvedConfig
from ..errors import GetpayinApiError
from ..http import execute

__all__ = ["Resource"]


class Resource:
    """Base of the resources that post a signed body.

    A key is sent, and makes the call retryable, only on an endpoint that honors
    it (``EndpointSpec.idempotent``); on any other it is dropped here.
    """

    def __init__(self, config: ResolvedConfig) -> None:
        self._config = config

    def _post(
        self,
        spec: EndpointSpec,
        params: Mapping[str, Any],
        *,
        idempotency_key: Optional[str] = None,
        replay_safe: Optional[bool] = None,
        envelope: bool = False,
        accept_statuses: Sequence[int] = (),
        unknown_outcome: type[GetpayinApiError] | None = None,
        bare_success: bool = False,
        confirm_success: bool = False,
        required_fields: Sequence[str] = (),
    ) -> Any:
        body = build_signed_body(
            spec, params, self._config.public_token, self._config.hash_token
        )

        return execute(
            self._config,
            method="POST",
            path=spec.path,
            body=body,
            idempotency_key=idempotency_key if spec.idempotent else None,
            replay_safe=replay_safe,
            envelope=envelope,
            accept_statuses=accept_statuses,
            unknown_outcome=unknown_outcome,
            bare_success=bare_success,
            confirm_success=confirm_success,
            required_fields=required_fields,
        )
