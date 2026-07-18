"""LLM client — Groq primary, Cerebras + NVIDIA fallbacks, Ollama last resort."""

import json
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

# Apply UI-saved keys (config/secrets.json) without overriding real env vars.
try:
    from secrets_store import load_secrets_into_environ
    load_secrets_into_environ()
except ImportError:
    pass

# Provider endpoints (all OpenAI-compatible)
PROVIDERS = {
    "groq": {
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "key_env": "GROQ_API_KEY",       # single key (fallback)
        "keys_env": "GROQ_API_KEYS",     # comma-separated pool (separate accounts)
        "extract_model": os.environ.get("GROQ_EXTRACT_MODEL", "llama-3.1-8b-instant"),
        "decide_model": os.environ.get("GROQ_DECIDE_MODEL", "llama-3.3-70b-versatile"),
    },
    "cerebras": {
        "url": "https://api.cerebras.ai/v1/chat/completions",
        "key_env": "CEREBRAS_API_KEY",
        "keys_env": "CEREBRAS_API_KEYS",
        "extract_model": os.environ.get("CEREBRAS_EXTRACT_MODEL", "gemma-4-31b"),
        "decide_model": os.environ.get("CEREBRAS_DECIDE_MODEL", "gpt-oss-120b"),
    },
    "nvidia": {
        "url": "https://integrate.api.nvidia.com/v1/chat/completions",
        "key_env": "NVIDIA_API_KEY",
        "keys_env": "NVIDIA_API_KEYS",
        "extract_model": os.environ.get("NVIDIA_EXTRACT_MODEL", "meta/llama-3.1-8b-instruct"),
        "decide_model": os.environ.get("NVIDIA_DECIDE_MODEL", "meta/llama-3.3-70b-instruct"),
    },
}

OLLAMA_API_URL = "http://localhost:11434/api/chat"
OLLAMA_EXTRACT_MODEL = os.environ.get("OLLAMA_EXTRACT_MODEL", "qwen2.5:3b")
OLLAMA_DECIDE_MODEL = os.environ.get("OLLAMA_DECIDE_MODEL", "qwen2.5:7b")

# Per-task routing. Each task has its own ordered chain: first entry = primary,
# rest = fallback on failure. Rationale (verified free-tier limits, 2026):
#   Extraction sends ~12K-char prompts x5/resume -> TOKEN-bound. Cerebras gemma-4-31b
#     has 30K TPM vs Groq's 6-12K, so Cerebras is primary (RPM-bound at 5/min = 12s
#     spacing). Groq 8B is the fallback.
#   Decision is low-volume but reasoning-heavy -> Groq llama-3.3-70b-versatile primary
#     (30 RPM, better latency); Cerebras gpt-oss-120b as fallback.
# Separate providers per task => separate rate-limit buckets, no contention.
_LEGACY_CHAIN = os.environ.get("LLM_FALLBACK_CHAIN", "")
EXTRACT_CHAIN = os.environ.get("EXTRACT_CHAIN", _LEGACY_CHAIN or "cerebras,groq,nvidia").split(",")
DECIDE_CHAIN = os.environ.get("DECIDE_CHAIN", _LEGACY_CHAIN or "groq,cerebras,nvidia").split(",")
MAX_RETRIES = 5

# ---- Proactive rate limiting (per provider+model) ----
# Free-tier limits (RPM, TPM) from provider docs. Limits are per-model and org-wide,
# so a bucket is keyed by (provider, model). We pace against BOTH request- and
# token-rate so we don't trip a 429; on a real 429 we still obey Retry-After.
MAX_OUTPUT_TOKENS = int(os.environ.get("MAX_OUTPUT_TOKENS", "2048"))

RATE_LIMITS = {
    ("groq", "llama-3.1-8b-instant"): (30, 6000),
    ("groq", "llama-3.3-70b-versatile"): (30, 12000),
    ("groq", "openai/gpt-oss-120b"): (30, 8000),
    ("groq", "openai/gpt-oss-20b"): (30, 8000),
    ("groq", "qwen/qwen3-32b"): (60, 6000),
    ("cerebras", "gemma-4-31b"): (5, 30000),
    ("cerebras", "gpt-oss-120b"): (5, 30000),
    ("cerebras", "zai-glm-4.7"): (5, 30000),
}
# NVIDIA hosted free limits aren't published -> pace gently and lean on Retry-After.
DEFAULT_LIMIT = (10, 6000)


class _RateLimiter:
    """Token-bucket limiter enforcing both requests/min and tokens/min."""

    def __init__(self, rpm, tpm):
        self.rpm = rpm
        self.tpm = tpm
        self.min_interval = 60.0 / rpm if rpm else 0.0
        self.lock = threading.Lock()
        self.last_start = 0.0
        self.tokens = float(tpm) if tpm else float("inf")
        self.last_refill = time.monotonic()

    def _refill(self, now):
        if self.tpm:
            self.tokens = min(self.tpm, self.tokens + (now - self.last_refill) * self.tpm / 60.0)
            self.last_refill = now

    def acquire(self, est_tokens):
        """Block until both an RPM slot and enough token budget are available."""
        with self.lock:
            now = time.monotonic()
            self._refill(now)
            wait_rpm = self.min_interval - (now - self.last_start)
            wait_tpm = 0.0
            if self.tpm and est_tokens > self.tokens:
                wait_tpm = (est_tokens - self.tokens) * 60.0 / self.tpm
            wait = max(wait_rpm, wait_tpm, 0.0)
            if wait > 0:
                time.sleep(wait)
                now = time.monotonic()
                self._refill(now)
            if self.tpm:
                self.tokens -= est_tokens
            self.last_start = time.monotonic()


_limiters = {}
_limiters_lock = threading.Lock()


def _get_limiter(provider, model, api_key):
    # One bucket per (provider, model, key): each key is a separate account/org,
    # so the effective limit is the SUM across keys.
    limits_key = (provider, model)
    bucket_key = (provider, model, api_key)
    with _limiters_lock:
        lim = _limiters.get(bucket_key)
        if lim is None:
            rpm, tpm = RATE_LIMITS.get(limits_key, DEFAULT_LIMIT)
            lim = _RateLimiter(rpm, tpm)
            _limiters[bucket_key] = lim
        return lim


def _estimate_tokens(messages):
    # ~4 chars/token for input, plus the output cap. Mirrors how Cerebras bills
    # (input + max_completion_tokens), so we never under-budget the token bucket.
    chars = sum(len(m.get("content", "")) for m in messages)
    return chars // 4 + MAX_OUTPUT_TOKENS


def _chain_for(task):
    return EXTRACT_CHAIN if task == "extract" else DECIDE_CHAIN


class _DeadKey(Exception):
    """A key rejected as invalid (401) — drop it from the pool."""


_dead_keys = set()
_rr = {}  # provider -> round-robin counter
_rr_lock = threading.Lock()


def _key_pool(provider):
    """All usable keys for a provider. Prefers the comma-separated pool
    ({PROVIDER}_API_KEYS = keys from separate accounts, each its own limit
    bucket); falls back to the single {PROVIDER}_API_KEY. Dead keys excluded."""
    provider = provider.strip().lower()
    if provider not in PROVIDERS:
        return []
    cfg = PROVIDERS[provider]
    raw = os.environ.get(cfg["keys_env"], "") or os.environ.get(cfg["key_env"], "")
    keys, seen = [], set()
    for k in raw.split(","):
        k = k.strip()
        if k and k not in seen and k not in _dead_keys:
            seen.add(k)
            keys.append(k)
    return keys


def _next_key_order(provider, keys):
    """Round-robin start position, then the rest as fallback. Spreading calls
    across keys is what turns N accounts into ~N x the throughput."""
    if len(keys) <= 1:
        return list(keys)
    with _rr_lock:
        i = _rr.get(provider, 0) % len(keys)
        _rr[provider] = i + 1
    return keys[i:] + keys[:i]


def configured_providers(task=None):
    """Providers that have at least one usable key, in the order they'd be tried.

    task=None merges both chains (dedup, order-preserving) for a global view.
    """
    if task in ("extract", "decide"):
        chain = _chain_for(task)
    else:
        seen = {}
        for p in EXTRACT_CHAIN + DECIDE_CHAIN:
            seen.setdefault(p.strip().lower(), None)
        chain = list(seen.keys())
    return [p.strip().lower() for p in chain
            if p.strip().lower() in PROVIDERS and _key_pool(p)]


# A browser-like User-Agent is REQUIRED: Groq and Cerebras sit behind Cloudflare,
# which rejects the default "Python-urllib/x.y" agent with 403 error code 1010.
USER_AGENT = "Mozilla/5.0 (compatible; OpenHireResumeScreener/1.0)"


def _post_json(url, payload, headers=None, timeout=120):
    data = json.dumps(payload).encode()
    hdrs = {"User-Agent": USER_AGENT}
    hdrs.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def _openai_chat(url, key, model, messages, json_mode=True, provider=None):
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.1,
        # Cap output: bounds latency, and stops Cerebras from over-estimating token
        # usage (it bills input + max_completion_tokens) which would throttle early.
        "max_tokens": MAX_OUTPUT_TOKENS,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }

    limiter = _get_limiter(provider, model, key) if provider else None
    est = _estimate_tokens(messages)

    for attempt in range(MAX_RETRIES):
        if limiter:
            limiter.acquire(est)  # proactive: wait for this key's RPM + TPM budget
        try:
            result = _post_json(url, payload, headers)
            return result["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as e:
            if e.code == 401:  # invalid key -> caller drops it from the pool
                raise _DeadKey(f"401 for key ...{key[-4:]}") from e
            if e.code in (429, 503) and attempt < MAX_RETRIES - 1:
                # Obey the server's Retry-After when present, else back off.
                retry_after = e.headers.get("Retry-After") if e.headers else None
                try:
                    delay = float(retry_after) if retry_after else min(2 ** attempt, 30)
                except (TypeError, ValueError):
                    delay = min(2 ** attempt, 30)
                time.sleep(delay)
                continue
            body = e.read().decode() if e.fp else ""
            raise RuntimeError(f"API error {e.code}: {body}") from e


def _provider_chat(provider, task, messages, json_mode=True):
    cfg = PROVIDERS[provider]
    keys = _key_pool(provider)
    if not keys:
        raise RuntimeError(f"{cfg['keys_env']}/{cfg['key_env']} not set")

    model = cfg["extract_model"] if task == "extract" else cfg["decide_model"]

    # Round-robin to a starting key (spreads load -> ~N x throughput), then use
    # the remaining keys as same-provider fallback for this one call.
    errors = []
    for key in _next_key_order(provider, keys):
        try:
            return _openai_chat(cfg["url"], key, model, messages, json_mode, provider=provider)
        except _DeadKey as e:
            _dead_keys.add(key)
            errors.append(str(e))
        except Exception as e:
            errors.append(f"key ...{key[-4:]}: {e}")
    raise RuntimeError("; ".join(errors) or "all keys failed")


def _ollama_chat(model, messages, json_mode=True):
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "options": {"temperature": 0.1},
    }
    if json_mode:
        payload["format"] = "json"

    result = _post_json(OLLAMA_API_URL, payload, timeout=180)
    return result["message"]["content"]


def chat(task, messages, json_mode=True):
    """Route by task to its own chain (primary first), falling back on failure.

    extract -> EXTRACT_CHAIN, decide -> DECIDE_CHAIN. Ollama is a last resort
    for either task if OLLAMA_FALLBACK is enabled.
    """
    errors = []

    for provider in _chain_for(task):
        provider = provider.strip().lower()
        if provider not in PROVIDERS:
            continue
        if not _key_pool(provider):
            continue
        try:
            return _provider_chat(provider, task, messages, json_mode)
        except Exception as e:
            errors.append(f"{provider}: {e}")

    if os.environ.get("OLLAMA_FALLBACK", "").lower() in ("1", "true", "yes"):
        try:
            model = OLLAMA_EXTRACT_MODEL if task == "extract" else OLLAMA_DECIDE_MODEL
            return _ollama_chat(model, messages, json_mode)
        except Exception as e:
            errors.append(f"ollama: {e}")

    raise RuntimeError("All providers failed:\n" + "\n".join(errors))


def extract_json(text):
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
    return json.loads(text)


def extract_call(messages):
    return chat("extract", messages, json_mode=True)


def decide_call(messages):
    return chat("decide", messages, json_mode=True)
