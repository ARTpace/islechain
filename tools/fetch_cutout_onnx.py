"""Download the ONNX matting weights used by the local cutout backend.

    python tools/fetch_cutout_onnx.py                 # 推荐模型
    python tools/fetch_cutout_onnx.py --model isnet-general-use u2net
    python tools/fetch_cutout_onnx.py --list
"""
import argparse
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import cutout_onnx  # noqa: E402


def md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open('rb') as handle:
        while chunk := handle.read(4 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(name: str) -> None:
    import urllib.request
    spec = cutout_onnx.MODELS[name]
    target = cutout_onnx.model_path(name)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file():
        print(f'{name}: 已存在 {target} ({target.stat().st_size / 1048576:.0f} MB)')
        return
    partial = target.with_name(target.name + '.partial')
    request = urllib.request.Request(spec['url'], headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(request, timeout=60) as response:
        total = int(response.headers.get('Content-Length') or 0)
        done = 0
        with partial.open('wb') as output:
            while chunk := response.read(1024 * 1024):
                output.write(chunk)
                done += len(chunk)
                if total:
                    print(f'\r{name}: {done / 1048576:.0f}/{total / 1048576:.0f} MB', end='', flush=True)
    print()
    digest = md5(partial)
    if spec.get('md5') and digest != spec['md5']:
        partial.unlink(missing_ok=True)
        raise SystemExit(f'{name}: 校验失败（{digest}），请重试')
    partial.replace(target)
    print(f'{name}: 完成 -> {target}')


def main() -> None:
    parser = argparse.ArgumentParser(description='下载本地抠图 ONNX 模型')
    parser.add_argument('--model', nargs='*', default=None, help='模型名，默认 birefnet-general-lite')
    parser.add_argument('--list', action='store_true', help='列出模型与下载状态')
    args = parser.parse_args()
    if args.list:
        for item in cutout_onnx.describe():
            state = f'已下载 {item["size_mb"]} MB' if item['ready'] else '未下载'
            print(f'{item["id"]:<24} {item["label"]:<22} {state:<16} {item["hint"]}')
        print(f'\n模型目录: {cutout_onnx.models_dir()}')
        return
    for name in args.model or ['birefnet-general-lite']:
        if name not in cutout_onnx.MODELS:
            raise SystemExit(f'未知模型 {name}，可用：{", ".join(cutout_onnx.MODELS)}')
        fetch(name)


if __name__ == '__main__':
    main()
