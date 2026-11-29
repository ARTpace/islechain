import hashlib

from core.static_cache import static_cache_control


def test_only_matching_content_hash_is_immutable(tmp_path):
    asset = tmp_path / 'app.js'
    asset.write_bytes(b'first')
    version = hashlib.sha256(b'first').hexdigest()[:16]
    assert 'immutable' in static_cache_control('app.js', f'v={version}'.encode(), asset)
    asset.write_bytes(b'changed content')
    assert static_cache_control('app.js', f'v={version}'.encode(), asset) == 'no-cache'
    for query in [b'', b'v=1', b'v=0123456789abcdef', f'v={version}&v={version}'.encode()]:
        assert static_cache_control('app.js', query, asset) == 'no-cache'
    assert static_cache_control('index.html', f'v={version}'.encode(), asset) == 'no-store'
    assert static_cache_control('private.json', f'v={version}'.encode(), asset) == 'no-cache'
