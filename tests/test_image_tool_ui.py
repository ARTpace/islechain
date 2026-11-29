"""Keep the migrated UI wired to its original business controls."""
import re
import subprocess
from pathlib import Path

import pytest

from test_frontend_static import Scripts

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('page', ['rmbg', 'gaoqingxiufu'])
def test_image_tool_contract(page):
    source = (ROOT / 'static/app' / f'{page}.html').read_text(encoding='utf-8')
    parser = Scripts()
    parser.feed(source)
    result = subprocess.run(['node', '--check'], input='\n'.join(parser.inline),
                            encoding='utf-8', capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr
    ids = re.findall(r'\bid="([^"]+)"', source.split('<script>')[0])
    assert len(ids) == len(set(ids))
    for required in ['uploadZone', 'fileInput', 'preview', 'mainGenBtn', 'progressInline']:
        assert required in ids
    assert '/static/css/tool-ui.css' in source
    assert '/static/modules/tool-ui.js' in source
    assert 'GalleryList' in source
    if page == 'rmbg':
        assert "'#advPanel .tool-toggle, [data-value]'" in source
        assert 'data-value="maskBlurVal"' in source
        assert 'data-value="maskOffsetVal"' in source
    else:
        assert 'data-checkbox="scaleEnabledToggle"' in source
        assert 'sizeInput.disabled = !scaleEnabledToggle.checked' in source
        output = source.split('class="tool-output-row"', 1)[1].split('class="tool-execution-status"', 1)[0]
        assert 'id="seedInput"' in output and 'id="mainGenBtn"' in output
