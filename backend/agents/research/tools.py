"""Only fixed browser operations are exposed. No JS, shell or headers from the model."""
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

ROLES = json.loads(Path(__file__).with_name("roles.json").read_bytes())
MAX_BYTES = 16 * 1024 * 1024


class Fault(Exception):
    """Fixed error code, never subprocess output or page text."""


def check_url(url):
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.netloc != parts.hostname
            or parts.fragment or len(url) > 2048 or re.search(r"[\s\\\x00-\x1f]", url)
            or re.search(r"(?i)(?:token|secret|key|signature|password|auth)=", url)):
        raise Fault("invalid-url")
    return parts.hostname


class Moli:
    def __init__(self, host, allowed):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", host):
            raise Fault("ssh-alias")
        self.host = host
        self.allowed = set(allowed)

        from .web import Web
        self.client = Web(host)
        self.receipts = []

    def _checked(self, response):
        self.receipts.append(response["evidence"])
        if response["state"] != "ok":
            raise Fault(response["state"])
        return response

    def fetch(self, url, *, referrer=None):
        if url not in self.allowed:
            raise Fault("url-denied")
        if referrer:
            if referrer not in self.allowed:
                raise Fault("referrer-denied")
            return self._checked(self.client.download(url, referrer))["data"]
        return json.dumps(self.browse(url)).encode()

    def browse(self, url):
        if url not in self.allowed:
            raise Fault("url-denied")
        page = self._checked(self.client.fetch(url))
        if page["url"] != url:
            raise Fault("unexpected-page")
        return page

    def search(self, query, site="baidu", language="zh", domain=None):
        return self._checked(self.client.search(query, site, language, domain))


class Registry:
    def __init__(self, role, **tools):
        self.role = ROLES[role]
        self.tools = tools

    def call(self, name, *args, **kwargs):
        if name not in self.role["tools"] or name not in self.tools:
            raise Fault("tool-denied")
        return self.tools[name](*args, **kwargs)
