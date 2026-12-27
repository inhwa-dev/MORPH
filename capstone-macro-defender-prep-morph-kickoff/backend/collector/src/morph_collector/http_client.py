from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit

import requests

from morph_collector.models import RobotsCheckResult, extract_origin

_REDIRECT_STATUSES = (301, 302, 303, 307, 308)
_RETRYABLE_STATUSES = (429, 500, 502, 503, 504)
_NON_ROBOTS_CONTENT_TYPES = frozenset(
    {
        "text/html",
        "application/xhtml+xml",
        "text/xml",
        "application/xml",
        "application/json",
    }
)
_HTML_ROBOTS_PREFIXES = (
    "<!doctype",
    "<html",
    "<head",
    "<body",
    "<script",
    "<meta",
    "<title",
    "<div",
    "<p>",
    "<h1",
    "<?xml",
    "<!--",
)
_HTML_ROBOTS_MARKERS = (
    "<!doctype html",
    "<html",
    "</html>",
    "<head>",
    "<body",
    "</body>",
    "<script",
)


def _get_header_ci(headers: dict[str, str], name: str) -> str:
    val = headers.get(name)
    if val is not None:
        return val
    target = name.lower()
    for k, v in headers.items():
        if k.lower() == target:
            return v
    return ""


def _validate_robots_200_payload(headers: dict[str, str], text: str) -> str | None:
    """Return an error reason if an HTTP 200 robots.txt response is actually HTML/markup/JSON."""
    content_type = _get_header_ci(headers, "Content-Type").split(";", 1)[0].strip().lower()
    if content_type in _NON_ROBOTS_CONTENT_TYPES or content_type.endswith(("+json", "+xml")):
        return f"robots.txt returned non-robots Content-Type '{content_type}' with HTTP 200"

    cleaned = text.lstrip("\ufeff \t\r\n")
    cleaned_lower = cleaned.lower()
    if cleaned_lower.startswith(_HTML_ROBOTS_PREFIXES):
        return "robots.txt returned HTML/markup error page with HTTP 200"

    if cleaned.startswith(("{", "[")):
        try:
            parsed_json = json.loads(cleaned)
            if isinstance(parsed_json, (dict, list)):
                return "robots.txt returned JSON payload with HTTP 200"
        except ValueError:
            pass

    for raw_line in text[:4096].splitlines():
        stripped = raw_line.lstrip("\ufeff \t")
        if not stripped or stripped.startswith("#"):
            continue
        low = stripped.lower()
        if any(marker in low for marker in _HTML_ROBOTS_MARKERS):
            return "robots.txt body contains HTML markup with HTTP 200"

    return None


class HttpFetchError(RuntimeError):
    """Raised when an HTTP request fails after bounded retries."""


class RequestPolicyError(HttpFetchError):
    """Raised when a URL or redirect target violates origin or robots.txt restrictions."""


class InvalidAttachmentContentError(HttpFetchError):
    """Raised when a downloaded attachment response is HTML or invalid for its expected type."""


@dataclass(frozen=True)
class _RobotsRule:
    allow: bool
    pattern: str
    regex: re.Pattern[str]

    @classmethod
    def compile(cls, *, allow: bool, pattern: str) -> _RobotsRule:
        end_anchor = pattern.endswith("$")
        core = pattern[:-1] if end_anchor else pattern
        parts = [re.escape(seg) for seg in core.split("*")]
        regex_str = "^" + ".*".join(parts) + (r"\Z" if end_anchor else "")
        return cls(allow=allow, pattern=pattern, regex=re.compile(regex_str))


class _RobotsRules:
    """RFC 9309 longest-match-wins robots.txt evaluator with fail-closed tie-breaking."""

    def __init__(self, groups: dict[str, list[_RobotsRule]]) -> None:
        self._groups = groups

    @classmethod
    def parse(cls, text: str) -> _RobotsRules:
        groups: dict[str, list[_RobotsRule]] = {}
        current_agents: list[str] = []
        seen_rule_in_group = False

        cleaned_text = text.lstrip("\ufeff")
        for raw_line in cleaned_text.splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue
            field, value = line.split(":", 1)
            directive = field.strip().lower()
            val = value.strip()

            if directive == "user-agent":
                if not val:
                    continue
                if seen_rule_in_group:
                    current_agents = []
                    seen_rule_in_group = False
                agent_key = val.lower()
                if agent_key not in current_agents:
                    current_agents.append(agent_key)
                groups.setdefault(agent_key, [])
            elif directive in ("allow", "disallow"):
                if not current_agents:
                    continue
                seen_rule_in_group = True
                if not val:
                    # Empty Disallow/Allow matches nothing (RFC 9309)
                    continue
                rule = _RobotsRule.compile(allow=(directive == "allow"), pattern=val)
                for agent_key in current_agents:
                    groups.setdefault(agent_key, []).append(rule)

        return cls(groups)

    @staticmethod
    def _extract_product_token(user_agent: str) -> str:
        token = user_agent.strip().split()[0] if user_agent.strip() else ""
        token = token.split("/", 1)[0]
        return token.lower()

    def _select_rules(self, user_agent: str) -> list[_RobotsRule]:
        product = self._extract_product_token(user_agent)
        best_len = 0
        matched_agents: list[str] = []

        if product:
            for agent in self._groups:
                if agent == "*":
                    continue
                if product.startswith(agent):
                    if len(agent) > best_len:
                        best_len = len(agent)
                        matched_agents = [agent]
                    elif len(agent) == best_len:
                        matched_agents.append(agent)

        if matched_agents:
            rules: list[_RobotsRule] = []
            for agent in matched_agents:
                rules.extend(self._groups[agent])
            return rules

        return list(self._groups.get("*", []))

    def can_fetch(self, user_agent: str, target_url: str) -> bool:
        split = urlsplit(target_url)
        target_path = split.path or "/"
        if split.query:
            target_path = f"{target_path}?{split.query}"

        rules = self._select_rules(user_agent)
        best_length = -1
        best_allow = True

        for rule in rules:
            if not rule.regex.match(target_path):
                continue
            rule_len = len(rule.pattern)
            if rule_len > best_length:
                best_length = rule_len
                best_allow = rule.allow
            elif rule_len == best_length and not rule.allow:
                # Fail-closed tie-breaker when Allow and Disallow have equal specificity
                best_allow = False

        return best_allow


@dataclass(frozen=True)
class _CachedRobots:
    checked_at: datetime
    robots_url: str
    status_kind: str  # 'parsed' | 'missing_404' | 'forbidden' | 'error'
    http_status: int | None
    parser: _RobotsRules | None = None
    reason: str = ""


class PoliteHttpClient:
    def __init__(
        self,
        user_agent: str,
        connect_timeout_sec: float = 5.0,
        read_timeout_sec: float = 15.0,
        max_retries: int = 3,
        request_delay_sec: float = 1.0,
        max_download_bytes: int = 30 * 1024 * 1024,
        allowed_origins: tuple[str, ...] | None = None,
        allow_missing_robots: bool = False,
        max_redirects: int = 5,
    ) -> None:
        self.user_agent = user_agent
        self.timeout = (connect_timeout_sec, read_timeout_sec)
        self.max_retries = max(1, max_retries)
        self.request_delay_sec = max(0.0, request_delay_sec)
        self.max_download_bytes = max_download_bytes
        self.allowed_origins = (
            frozenset(extract_origin(o) for o in allowed_origins)
            if allowed_origins is not None
            else None
        )
        self.allow_missing_robots = allow_missing_robots
        self.max_redirects = max(0, max_redirects)
        self._last_request_monotonic: float | None = None
        self._robots_cache: dict[str, _CachedRobots] = {}
        self._session = requests.Session()
        self._session.headers.update(
            {
                "User-Agent": user_agent,
                "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.5",
            }
        )

    def close(self) -> None:
        self._session.close()

    def _sleep_if_needed(self) -> None:
        if self._last_request_monotonic is not None and self.request_delay_sec > 0:
            elapsed = time.monotonic() - self._last_request_monotonic
            remaining = self.request_delay_sec - elapsed
            if remaining > 0:
                time.sleep(remaining)
        self._last_request_monotonic = time.monotonic()

    def _validate_origin(self, url: str) -> str:
        try:
            origin = extract_origin(url)
        except ValueError as exc:
            raise RequestPolicyError(str(exc)) from exc
        if self.allowed_origins is not None and origin not in self.allowed_origins:
            raise RequestPolicyError(
                f"Blocked request to disallowed origin '{origin}' (url={url})"
            )
        return origin

    def _raw_get_with_retry(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        stream: bool = False,
        allow_statuses: tuple[int, ...] = (),
    ) -> requests.Response:
        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            self._sleep_if_needed()
            try:
                resp = self._session.get(
                    url,
                    headers=headers,
                    timeout=self.timeout,
                    stream=stream,
                    allow_redirects=False,
                )
                if resp.status_code in allow_statuses or resp.status_code in _REDIRECT_STATUSES:
                    return resp
                if resp.status_code in _RETRYABLE_STATUSES:
                    status = resp.status_code
                    resp.close()
                    last_error = HttpFetchError(f"HTTP {status} for {url}")
                elif 500 <= resp.status_code < 600:
                    status = resp.status_code
                    resp.close()
                    raise HttpFetchError(f"HTTP {status} (server error) for {url}")
                elif 400 <= resp.status_code < 500:
                    status = resp.status_code
                    resp.close()
                    raise HttpFetchError(f"HTTP {status} (non-retryable) for {url}")
                elif 200 <= resp.status_code < 300:
                    return resp
                else:
                    status = resp.status_code
                    resp.close()
                    raise HttpFetchError(f"Unexpected HTTP {status} for {url}")
            except HttpFetchError:
                raise
            except requests.RequestException as exc:
                last_error = exc

            if attempt < self.max_retries:
                backoff = min(4.0, float(2 ** (attempt - 1)))
                time.sleep(backoff)

        raise HttpFetchError(f"Failed after {self.max_retries} attempts for {url}: {last_error}")

    def _fetch_robots_for_origin(self, origin: str) -> _CachedRobots:
        cached = self._robots_cache.get(origin)
        if cached is not None:
            return cached

        robots_url = f"{origin}/robots.txt"
        checked_at = datetime.now(timezone.utc)
        current_url = robots_url

        try:
            for hop in range(self.max_redirects + 1):
                self._validate_origin(current_url)
                resp = self._raw_get_with_retry(current_url, allow_statuses=(401, 403, 404))
                try:
                    if resp.status_code in _REDIRECT_STATUSES:
                        location = resp.headers.get("Location")
                        if not location:
                            raise HttpFetchError(f"Redirect without Location header for {current_url}")
                        if hop >= self.max_redirects:
                            raise HttpFetchError(f"Too many redirects fetching {robots_url}")
                        current_url = urljoin(current_url, location)
                        continue

                    if resp.status_code == 404:
                        entry = _CachedRobots(
                            checked_at=checked_at,
                            robots_url=robots_url,
                            status_kind="missing_404",
                            http_status=404,
                            reason="robots.txt returned 404 Not Found (absence of rules is not explicit permission)",
                        )
                    elif resp.status_code in (401, 403):
                        entry = _CachedRobots(
                            checked_at=checked_at,
                            robots_url=robots_url,
                            status_kind="forbidden",
                            http_status=resp.status_code,
                            reason=f"robots.txt returned HTTP {resp.status_code}",
                        )
                    elif resp.status_code == 200:
                        if not resp.encoding or resp.encoding.lower() == "iso-8859-1":
                            resp.encoding = resp.apparent_encoding or "utf-8"
                        robots_text = resp.text
                        invalid_reason = _validate_robots_200_payload(resp.headers, robots_text)
                        if invalid_reason is not None:
                            entry = _CachedRobots(
                                checked_at=checked_at,
                                robots_url=robots_url,
                                status_kind="error",
                                http_status=200,
                                parser=None,
                                reason=invalid_reason,
                            )
                        else:
                            parser = _RobotsRules.parse(robots_text)
                            entry = _CachedRobots(
                                checked_at=checked_at,
                                robots_url=robots_url,
                                status_kind="parsed",
                                http_status=200,
                                parser=parser,
                            )
                    else:
                        entry = _CachedRobots(
                            checked_at=checked_at,
                            robots_url=robots_url,
                            status_kind="error",
                            http_status=resp.status_code,
                            reason=f"Unexpected HTTP {resp.status_code} fetching robots.txt",
                        )
                    self._robots_cache[origin] = entry
                    return entry
                finally:
                    resp.close()
        except HttpFetchError as exc:
            entry = _CachedRobots(
                checked_at=checked_at,
                robots_url=robots_url,
                status_kind="error",
                http_status=None,
                reason=str(exc),
            )
            self._robots_cache[origin] = entry
            return entry

        entry = _CachedRobots(
            checked_at=checked_at,
            robots_url=robots_url,
            status_kind="error",
            http_status=None,
            reason=f"Redirect limit exceeded for {robots_url}",
        )
        self._robots_cache[origin] = entry
        return entry

    def check_robots(self, target_url: str) -> RobotsCheckResult:
        """Check origin and robots.txt rules for a specific URL (cached per origin)."""
        try:
            origin = self._validate_origin(target_url)
        except RequestPolicyError as exc:
            return RobotsCheckResult(
                checked_at=datetime.now(timezone.utc),
                status="disallowed",
                http_status=None,
                robots_url=target_url,
                reason=str(exc),
            )

        entry = self._fetch_robots_for_origin(origin)
        if entry.status_kind == "missing_404":
            return RobotsCheckResult(
                checked_at=entry.checked_at,
                status="missing_404",
                http_status=404,
                robots_url=entry.robots_url,
                reason=entry.reason,
            )
        if entry.status_kind == "forbidden":
            return RobotsCheckResult(
                checked_at=entry.checked_at,
                status="forbidden",
                http_status=entry.http_status,
                robots_url=entry.robots_url,
                reason=entry.reason,
            )
        if entry.status_kind == "error" or entry.parser is None:
            return RobotsCheckResult(
                checked_at=entry.checked_at,
                status="error",
                http_status=entry.http_status,
                robots_url=entry.robots_url,
                reason=entry.reason,
            )

        allowed = entry.parser.can_fetch(self.user_agent, target_url)
        return RobotsCheckResult(
            checked_at=entry.checked_at,
            status="allowed" if allowed else "disallowed",
            http_status=entry.http_status,
            robots_url=entry.robots_url,
            reason="" if allowed else f"Disallowed by robots.txt rule for {target_url}",
        )

    def _enforce_url_policy(self, url: str) -> None:
        self._validate_origin(url)
        robots_res = self.check_robots(url)
        if robots_res.status == "allowed":
            return
        if robots_res.status == "missing_404" and self.allow_missing_robots:
            return
        raise RequestPolicyError(
            f"Blocked by robots/origin policy (status={robots_res.status}) for {url}: {robots_res.reason}"
        )

    def _request_with_policy_and_redirects(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        stream: bool = False,
    ) -> requests.Response:
        current_url = url
        for hop in range(self.max_redirects + 1):
            self._enforce_url_policy(current_url)
            resp = self._raw_get_with_retry(current_url, headers=headers, stream=stream)
            if resp.status_code in _REDIRECT_STATUSES:
                location = resp.headers.get("Location")
                resp.close()
                if not location:
                    raise HttpFetchError(f"Redirect without Location header for {current_url}")
                if hop >= self.max_redirects:
                    raise HttpFetchError(f"Exceeded max redirects ({self.max_redirects}) for {url}")
                current_url = urljoin(current_url, location)
                continue
            return resp
        raise HttpFetchError(f"Exceeded max redirects ({self.max_redirects}) for {url}")

    def get_text(self, url: str, *, referer: str | None = None) -> str:
        headers = {"Referer": referer} if referer else None
        resp = self._request_with_policy_and_redirects(url, headers=headers, stream=False)
        try:
            if not resp.encoding or resp.encoding.lower() == "iso-8859-1":
                resp.encoding = resp.apparent_encoding or "utf-8"
            return resp.text
        finally:
            resp.close()

    def download_bytes(self, url: str, *, referer: str | None = None) -> bytes:
        headers = {"Referer": referer} if referer else None
        resp = self._request_with_policy_and_redirects(url, headers=headers, stream=True)
        try:
            content_type = _get_header_ci(resp.headers, "Content-Type").split(";", 1)[0].strip().lower()
            path_lower = urlsplit(url).path.lower()
            if path_lower.endswith(".pdf") and content_type in ("text/html", "application/xhtml+xml"):
                raise InvalidAttachmentContentError(
                    f"Expected PDF response for {url}, got Content-Type '{content_type}'"
                )
            content_encoding = _get_header_ci(resp.headers, "Content-Encoding").strip().lower()
            expected_length: int | None = None
            raw_content_length = _get_header_ci(resp.headers, "Content-Length").strip()
            if raw_content_length and content_encoding in ("", "identity"):
                try:
                    parsed_len = int(raw_content_length)
                    if parsed_len > 0:
                        expected_length = parsed_len
                except ValueError:
                    expected_length = None

            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                total += len(chunk)
                if total > self.max_download_bytes:
                    raise HttpFetchError(
                        f"Attachment exceeds max allowed size ({self.max_download_bytes} bytes): {url}"
                    )
                chunks.append(chunk)
            if total == 0:
                raise HttpFetchError(f"Downloaded empty response (0 bytes) for {url}")
            if expected_length is not None and total != expected_length:
                raise InvalidAttachmentContentError(
                    f"Truncated attachment download: received {total} of {expected_length} bytes for {url}"
                )
            return b"".join(chunks)
        finally:
            resp.close()
