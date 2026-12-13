"""A polite HTTP client: retries with backoff, timeouts, one session per thread."""

from __future__ import annotations

import threading

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from jobpilot import __version__

USER_AGENT = f"job-autopilot/{__version__} (personal job-search bot; python-requests)"


class Http:
    def __init__(self, timeout: float = 30.0, retries: int = 3, user_agent: str = USER_AGENT):
        self.timeout = timeout
        self.retries = retries
        self.user_agent = user_agent
        self._local = threading.local()

    @property
    def session(self) -> requests.Session:
        session = getattr(self._local, "session", None)
        if session is None:
            session = requests.Session()
            retry = Retry(
                total=self.retries,
                backoff_factor=1.5,
                status_forcelist=(429, 500, 502, 503, 504),
                allowed_methods=frozenset({"GET", "POST"}),
                respect_retry_after_header=True,
            )
            adapter = HTTPAdapter(max_retries=retry, pool_maxsize=16)
            session.mount("https://", adapter)
            session.mount("http://", adapter)
            session.headers.update({"User-Agent": self.user_agent, "Accept": "application/json"})
            self._local.session = session
        return session

    def get_json(self, url: str, **kwargs):
        response = self.session.get(url, timeout=kwargs.pop("timeout", self.timeout), **kwargs)
        response.raise_for_status()
        return response.json()

    def post_json(self, url: str, payload: dict, **kwargs):
        response = self.session.post(url, json=payload, timeout=kwargs.pop("timeout", self.timeout), **kwargs)
        response.raise_for_status()
        return response.json()

    def post(self, url: str, **kwargs) -> requests.Response:
        response = self.session.post(url, timeout=kwargs.pop("timeout", self.timeout), **kwargs)
        response.raise_for_status()
        return response

    def patch(self, url: str, **kwargs) -> requests.Response:
        response = self.session.patch(url, timeout=kwargs.pop("timeout", self.timeout), **kwargs)
        response.raise_for_status()
        return response
