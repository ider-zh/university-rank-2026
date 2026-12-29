"""Private source-host mechanics for the Wikidata-only seed pipeline."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
try:
    import resource
except ImportError:  # Importable for offline unit tests on Windows.
    resource = None
import subprocess
import time


def read(path): return json.loads(Path(path).read_text(encoding='utf-8'))
def sha(data): return hashlib.sha256(data).hexdigest()
def file_sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(8 * 1024**2), b''): h.update(chunk)
    return h.hexdigest()
def literal(value): return "'" + str(value).replace("'", "''") + "'"
def save(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.partial')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def sql(duckdb, database, script, directory):
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=False)
    path = directory / 'query.sql'; path.write_text(script, encoding='utf-8')
    if resource is not None:
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        target = min(1048575, hard) if hard != resource.RLIM_INFINITY else 1048575
        if soft < target: resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))
    start = time.monotonic()
    with (directory / 'native.log').open('wb') as log:
        result = subprocess.run([str(duckdb), '-batch', '-bail', '-init', '/dev/null', str(database), '-f', str(path)],
                                stdout=log, stderr=log, check=False)
    save(directory / 'execution.json', {'returncode': result.returncode, 'wall_seconds': time.monotonic() - start,
        'sql_sha256': file_sha(path), 'open_file_soft_limit': resource.getrlimit(resource.RLIMIT_NOFILE)[0] if resource else None})
    if result.returncode: raise RuntimeError('Native SQL failed; private diagnostics: ' + str(directory / 'native.log'))


def settings(root, *, threads=44, memory='256GB'):
    return f"SET threads={int(threads)}; SET memory_limit={literal(memory)}; SET temp_directory={literal(Path(root)/'spill')}; SET enable_progress_bar=false;\n"


def bind_source(space):
    space = Path(space).resolve(); manifest = read(space / 'manifest.json')
    if not manifest.get('scan_complete') or not manifest.get('raw_byte_audit_passed') or not manifest.get('projection_counts_audit_passed'):
        raise ValueError('Full audited local query space required')
    return {'query_space': str(space), 'root_manifest_sha256': file_sha(space / 'manifest.json'),
            'snapshot_id': manifest['snapshot_id'], 'source_verification': manifest['source_verification'],
            'source_counts': manifest['counts'], 'publication_allowed': False}
