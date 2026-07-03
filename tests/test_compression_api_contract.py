"""Contract-style tests for SDK request/response and error mapping behavior."""

from __future__ import annotations

from unittest.mock import patch

import pytest
import requests

from qas_sdk import QASAPIError, QASClient


class _MockResponse:
    def __init__(
        self,
        *,
        status_code: int,
        payload: dict[str, object] | None = None,
        text: str = "",
        json_error: bool = False,
    ) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self._json_error = json_error

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            err = requests.HTTPError(f"{self.status_code} error")
            err.response = self
            raise err

    def json(self) -> dict[str, object]:
        if self._json_error:
            raise ValueError("invalid json")
        if self._payload is None:
            return {}
        return self._payload


class TestCompressionAPIContract:
    def test_request_returns_json_payload_on_success(self) -> None:
        client = QASClient(base_url="https://example.test", access_token="token")

        with patch("qas_sdk.client.requests.request") as mock_request:
            mock_request.return_value = _MockResponse(
                status_code=200,
                payload={"job_id": "job-123", "status": "SUBMITTED"},
            )
            result = client._request("GET", "/api/public/v1/circuit-compression/jobs/job-123")

        assert result["job_id"] == "job-123"
        assert result["status"] == "SUBMITTED"

    def test_request_uses_detail_from_error_payload(self) -> None:
        client = QASClient(base_url="https://example.test", access_token="token")

        with patch("qas_sdk.client.requests.request") as mock_request:
            mock_request.return_value = _MockResponse(
                status_code=403,
                payload={"detail": "Forbidden by policy"},
            )

            with pytest.raises(QASAPIError, match="Forbidden by policy"):
                client._request("GET", "/api/public/v1/circuit-compression/jobs/job-123")

    def test_request_uses_message_when_detail_missing(self) -> None:
        client = QASClient(base_url="https://example.test", access_token="token")

        with patch("qas_sdk.client.requests.request") as mock_request:
            mock_request.return_value = _MockResponse(
                status_code=400,
                payload={"message": "Invalid input"},
            )

            with pytest.raises(QASAPIError, match="Invalid input"):
                client._request("POST", "/api/public/v1/circuit-compression/jobs", json={})

    def test_request_falls_back_to_response_text_for_non_json_errors(self) -> None:
        client = QASClient(base_url="https://example.test", access_token="token")

        with patch("qas_sdk.client.requests.request") as mock_request:
            mock_request.return_value = _MockResponse(
                status_code=500,
                text="backend unavailable",
                json_error=True,
            )

            with pytest.raises(QASAPIError, match="backend unavailable"):
                client._request("GET", "/api/public/v1/circuit-compression/jobs/job-123")

    def test_request_appends_terms_guidance_for_terms_errors(self) -> None:
        client = QASClient(base_url="https://example.test", access_token="token")

        with patch("qas_sdk.client.requests.request") as mock_request:
            mock_request.return_value = _MockResponse(
                status_code=403,
                payload={"detail": "Terms must be accepted"},
            )

            with pytest.raises(QASAPIError) as exc:
                client._request("GET", "/api/public/v1/circuit-compression/jobs/job-123")

        assert "Please accept the Terms & Conditions" in str(exc.value)

    def test_request_retries_once_after_401_with_refreshed_token(self) -> None:
        client = QASClient(base_url="https://example.test", access_token="old-token")

        first = _MockResponse(status_code=401, payload={"detail": "Unauthorized"})
        second = _MockResponse(status_code=200, payload={"status": "COMPLETED"})

        with (
            patch("qas_sdk.client.requests.request", side_effect=[first, second]) as mock_request,
            patch.object(client, "refresh_access_token") as mock_refresh,
            patch.object(
                client,
                "_get_headers",
                side_effect=[
                    {"Authorization": "Bearer old-token"},
                    {"Authorization": "Bearer new-token"},
                ],
            ),
        ):
            result = client._request("GET", "/api/public/v1/circuit-compression/jobs/job-123")

        assert result == {"status": "COMPLETED"}
        assert mock_request.call_count == 2
        mock_refresh.assert_called_once()

    def test_request_raises_qas_api_error_on_transport_exception(self) -> None:
        client = QASClient(base_url="https://example.test", access_token="token")

        with patch("qas_sdk.client.requests.request") as mock_request:
            mock_request.side_effect = requests.RequestException("network down")

            with pytest.raises(QASAPIError, match="network down"):
                client._request("GET", "/api/public/v1/circuit-compression/jobs/job-123")
