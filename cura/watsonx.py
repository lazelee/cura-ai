"""Minimal watsonx.ai REST client (no SDK needed).

Endpoints used:
- IAM token:     POST https://iam.cloud.ibm.com/identity/token
- Chat:          POST {WATSONX_URL}/ml/v1/text/chat?version=...
- Text detection (Granite Guardian): POST {WATSONX_URL}/ml/v1/text/detection?version=...

Use the Toronto region (https://ca-tor.ml.cloud.ibm.com) so health data stays in Canada.
Verify on the first live run: model IDs available in the region, and whether
text detection is offered there. If it isn't, run Granite Guardian through the
chat endpoint in Toronto rather than sending replies to another region.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import requests

from .config import Settings

IAM_URL = "https://iam.cloud.ibm.com/identity/token"


class WatsonxError(RuntimeError):
    pass


@dataclass
class WatsonxClient:
    settings: Settings
    timeout: float = 20.0
    _token: str | None = None
    _token_expires: float = 0.0

    def _bearer(self) -> str:
        if self._token and time.time() < self._token_expires - 60:
            return self._token
        if not self.settings.watsonx_api_key:
            raise WatsonxError("WATSONX_API_KEY is not set")
        resp = requests.post(
            IAM_URL,
            data={"grant_type": "urn:ibm:params:oauth:grant-type:apikey", "apikey": self.settings.watsonx_api_key},
            headers={"Accept": "application/json"},
            timeout=self.timeout,
        )
        if resp.status_code != 200:
            raise WatsonxError(f"IAM token request failed: HTTP {resp.status_code}")
        body = resp.json()
        self._token = body["access_token"]
        self._token_expires = float(body.get("expiration", time.time() + 3000))
        return self._token

    def _post(self, path: str, payload: dict) -> dict:
        url = f"{self.settings.watsonx_url.rstrip('/')}{path}?version={self.settings.watsonx_api_version}"
        resp = requests.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {self._bearer()}", "Content-Type": "application/json",
                     "Accept": "application/json"},
            timeout=self.timeout,
        )
        if resp.status_code != 200:
            # Never include the reply text in errors or logs.
            raise WatsonxError(f"watsonx.ai {path} failed: HTTP {resp.status_code}")
        return resp.json()

    def chat(self, model_id: str, system: str, user: str, max_tokens: int = 500) -> str:
        payload = {
            "model_id": model_id,
            "project_id": self.settings.watsonx_project_id,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0,
            "max_tokens": max_tokens,
        }
        body = self._post("/ml/v1/text/chat", payload)
        try:
            return body["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as exc:
            raise WatsonxError("unexpected chat response shape") from exc

    def detect(self, text: str, threshold: float = 0.4) -> dict:
        payload = {
            "input": text,
            "project_id": self.settings.watsonx_project_id,
            "detectors": {"granite_guardian": {"threshold": threshold}},
        }
        return self._post("/ml/v1/text/detection", payload)
