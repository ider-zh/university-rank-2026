"""One RSS response in, GNews records out. No credentials or network transport."""
import ctypes
import errno
import io
import json
import os
import re
import sys


def isolate():
    if sys.platform == 'linux':
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (6, 7))
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        lib = ctypes.CDLL('libseccomp.so.2')
        lib.seccomp_init.restype = ctypes.c_void_p
        ctx = ctypes.c_void_p(lib.seccomp_init(0x7fff0000))  # SCMP_ACT_ALLOW
        if not ctx:
            raise RuntimeError('seccomp')
        for name in ('socket','socketpair','connect','sendto','sendmsg','sendmmsg','execve',
                     'execveat','fork','vfork','clone','clone3','io_uring_setup'):
            nr = lib.seccomp_syscall_resolve_name(name.encode())
            if nr < 0 or lib.seccomp_rule_add(ctx, 0x50000 | errno.EPERM, nr, 0):
                raise RuntimeError('seccomp rule')
        if lib.seccomp_load(ctx):
            raise RuntimeError('seccomp load')
        lib.seccomp_release(ctx)

    def audit(event, args):
        if event.startswith(('socket.', 'subprocess.', 'os.exec', 'os.spawn', 'os.fork', 'os.system')):
            raise PermissionError('Offline parser')
    sys.addaudithook(audit)


def main():
    isolate()
    import feedparser
    import requests
    from importlib.metadata import version
    from gnews import GNews

    if version('gnews') != '0.8.6':
        raise ValueError('Unexpected version')
    request = json.loads(sys.stdin.buffer.read(5 << 20))
    xml = request['xml'].encode()
    if not xml or len(xml) > 3 << 20 or re.search(br'<!\s*(DOCTYPE|ENTITY)\b', xml, re.I):
        raise ValueError('Invalid payload')
    blocked = 0

    def no_head(*args, **kwargs):
        # GNews catches this and retains the original RSS link.
        nonlocal blocked
        blocked += 1
        raise PermissionError('No redirect resolution')

    requests.head = no_head

    class LocalFeed(GNews):
        used = False

        def _fetch_feed(self, url):
            if self.used:
                raise ValueError('One response only')
            self.used = True
            data = feedparser.parse(io.BytesIO(xml), resolve_relative_uris=False,
                                    sanitize_html=False)
            data.status = 200
            self.total = len(data.entries)
            return data

        def _process(self, item):
            # Some publishers omit source. Preserve this signal for quarantine.
            if not isinstance(item.get('source'), dict):
                item['source'] = {}
            if not item.get('link'):
                return None
            return super()._process(item)

    client = LocalFeed(language='en', country='US', max_results=100, max_retries=0)
    records = client.get_news(request['query'])
    rows = []
    for item in records:
        src = item['publisher']
        rows.append(dict(title=item['title'], url=item['url'], date=item['published date'],
                         publisher=src.get('title',''), origin=src.get('href','')))
    print(json.dumps(dict(version='0.8.6', entries=client.total, blocked=blocked,
                          rows=rows), ensure_ascii=True))


if __name__ == '__main__':
    try:
        main()
    except Exception:
        sys.exit(1)
