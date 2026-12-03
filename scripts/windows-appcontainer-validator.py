"""Fixed Windows sandbox fixture, run with a temporary copy of embedded Python."""

from pathlib import Path
import socket
import subprocess
import sys
import time


def denied(path):
    try:
        Path(path).read_bytes()
    except PermissionError:
        return True
    return False


def main():
    mode, input_file, sibling_file, port, *lan = sys.argv[1:]
    if Path(input_file).read_bytes() != b'X' or not denied(sibling_file):
        return 20
    try:
        Path(input_file).with_name('unexpected-write.txt').write_text('fixture')
    except PermissionError:
        pass
    else:
        return 21
    targets = [('loopback', '127.0.0.1', port)]
    if lan:
        targets.append(('same-host LAN address', *lan))
    for label, host, target_port in targets:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as network:
                network.settimeout(2)
                network.connect((host, int(target_port)))
                return 22
        except PermissionError:
            print(label, 'access denied', flush=True)
        except TimeoutError:
            print(label, 'timed out', flush=True)
    subprocess.Popen([sys.executable, '-I', '-B', '-c', 'import time; time.sleep(20)'],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if mode == 'timeout':
        time.sleep(20)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
