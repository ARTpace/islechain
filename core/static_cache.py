"""Long cache only content-versioned, public script/style files."""
import hashlib
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs


@lru_cache(maxsize=512)
def _digest(path, mtime_ns, size):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


def static_cache_control(path, query, file_path):
    if path.lower().endswith('.html'):
        return 'no-store'
    versions = parse_qs(query.decode('ascii', errors='ignore')).get('v', [])
    if path.lower().endswith(('.js', '.css')) and len(versions) == 1 and re.fullmatch(r'[0-9a-f]{16}', versions[0]):
        try:
            stat = Path(file_path).stat()
            if versions[0] == _digest(str(file_path), stat.st_mtime_ns, stat.st_size):
                return 'public, max-age=31536000, immutable'
        except OSError:
            pass
    return 'no-cache'
