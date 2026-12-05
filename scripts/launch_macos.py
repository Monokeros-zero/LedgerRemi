import fcntl
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time


PROJECT = Path(__file__).resolve().parents[1]
RUNTIME = PROJECT / '.remi-run'
LOG = RUNTIME / 'server.log'
PORT = 8737
URL = f'http://127.0.0.1:{PORT}/'
LSOF = '/usr/sbin/lsof'


def command_output(*args):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          text=True).stdout


def listeners():
    output = command_output(LSOF, '-nP', f'-iTCP:{PORT}', '-sTCP:LISTEN', '-Fp')
    return {int(line[1:]) for line in output.splitlines() if line.startswith('p') and line[1:].isdigit()}


def is_local_remi(pid):
    cwd = command_output(LSOF, '-nP', '-a', '-u', str(os.getuid()), '-p', str(pid), '-d', 'cwd', '-Fn')
    if f'n{PROJECT}' not in cwd.splitlines():
        return False
    command = command_output('/bin/ps', '-ww', '-p', str(pid), '-o', 'command=').strip()
    return bool(re.search(r'\s-m\s+remi(?:\s+--open)?$', command))


def choose_action():
    return command_output(
        '/usr/bin/osascript', '-e',
        'button returned of (display dialog "知余服务已运行。" with title "知余" '
        'buttons {"取消", "打开页面", "重启服务"} default button "打开页面" cancel button "取消")',
    ).strip()


def wait_until(check, seconds=12):
    deadline = time.monotonic() + seconds
    while not check():
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)
    return True


def is_ready():
    connection = HTTPConnection('127.0.0.1', PORT, timeout=0.5)
    try:
        connection.request('GET', '/api/status')
        response = connection.getresponse()
        data = json.loads(response.read(4096)) if response.status == 200 else None
        return isinstance(data, dict) and 'configured' in data and 'idle_seconds' in data
    except (OSError, ValueError, HTTPException):
        return False
    finally:
        connection.close()


def stop(pid):
    if listeners() != {pid} or not is_local_remi(pid):
        raise RuntimeError('服务状态已变化，请再次双击「启动知余」。')
    os.kill(pid, signal.SIGINT)
    if not wait_until(lambda: pid not in listeners()):
        raise RuntimeError('知余尚未停止，请等待正在处理的操作完成后重试。')


def start():
    if listeners():
        raise RuntimeError(f'端口 {PORT} 已被占用。')
    with LOG.open('w', encoding='utf-8') as log:
        process = subprocess.Popen([sys.executable, '-m', 'remi'], cwd=PROJECT, stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    if not wait_until(lambda: process.poll() is not None or is_ready()) or process.poll() is not None:
        raise RuntimeError(f'知余服务未能启动，请查看日志 {LOG}')


def launch():
    running = listeners()
    if running:
        if len(running) != 1 or not is_local_remi(pid := next(iter(running))):
            raise RuntimeError(f'端口 {PORT} 已被其他服务占用，或现有知余使用了自定义启动参数。')
        action = choose_action()
        if action == '重启服务':
            stop(pid)
            start()
        elif action != '打开页面':
            return
    else:
        start()
    subprocess.run(['/usr/bin/open', URL], check=True)


def main():
    try:
        RUNTIME.mkdir(exist_ok=True)
        with (RUNTIME / 'launcher.lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return 0
            launch()
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(error, file=sys.stderr)
        command_output('/usr/bin/osascript', '-e', 'on run argv', '-e',
                       'display alert "知余启动失败" message (item 1 of argv) as critical',
                       '-e', 'end run', str(error))
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
