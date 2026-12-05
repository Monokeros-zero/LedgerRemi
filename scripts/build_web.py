"""Build the Flutter web client and stage the local renderer and typefaces."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import NamedTemporaryFile
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'flutter_app'
FONT_CACHE = APP / '.fonts'
NOTO_CJK = 'https://raw.githubusercontent.com/notofonts/noto-cjk/523d033d6cb47f4a80c58a35753646f5c3608a78'
NOTO_EMOJI = 'https://raw.githubusercontent.com/googlefonts/noto-emoji/8998f5dd683424a73e2314a8c1f1e359c19e8742'
FONT_FILES = {
    'RemiSans.ttf': f'{NOTO_CJK}/Sans/Variable/TTF/Subset/NotoSansSC-VF.ttf',
    'RemiSans-LICENSE.txt': f'{NOTO_CJK}/LICENSE',
    'RemiEmoji.ttf': f'{NOTO_EMOJI}/fonts/NotoColorEmoji.ttf',
    'RemiEmoji-LICENSE.txt': f'{NOTO_EMOJI}/LICENSE',
}


def download_font(name, url):
    target = FONT_CACHE / name
    if target.is_file():
        return target
    with NamedTemporaryFile(dir=FONT_CACHE, delete=False) as temporary:
        path = Path(temporary.name)
        try:
            with urlopen(url, timeout=60) as response:
                shutil.copyfileobj(response, temporary)
        except Exception:
            temporary.close()
            path.unlink(missing_ok=True)
            raise
    path.replace(target)
    return target


def main():
    parser = argparse.ArgumentParser(description='构建知余 Flutter Web')
    parser.add_argument('--offline', action='store_true', help='使用本机已缓存的依赖和字体')
    args = parser.parse_args()

    environment = os.environ.copy()
    flutter = shutil.which('flutter')
    local_sdk = ROOT / '.flutter-sdk'
    if flutter is None:
        executable = local_sdk / 'flutter' / 'bin' / ('flutter.bat' if os.name == 'nt' else 'flutter')
        if not executable.is_file():
            raise SystemExit('请先安装 Flutter，并将 flutter 加入 PATH。')
        flutter = str(executable)
        environment.setdefault('PUB_CACHE', str(local_sdk / 'pub-cache'))

    FONT_CACHE.mkdir(exist_ok=True)
    if args.offline:
        fonts = [FONT_CACHE / name for name in FONT_FILES]
        missing = [file.name for file in fonts if not file.is_file()]
        if missing:
            raise SystemExit(f"离线构建缺少字体文件：{', '.join(missing)}")
        subprocess.run([flutter, 'pub', 'get', '--offline'], cwd=APP, env=environment, check=True)
    else:
        fonts = [download_font(name, url) for name, url in FONT_FILES.items()]
    output = APP / 'build' / 'web'
    ready = output / '.remi-ready'
    ready.unlink(missing_ok=True)
    command = [flutter, 'build', 'web', '--release', '--base-href', '/ui/',
               '--no-web-resources-cdn', '--csp']
    if args.offline:
        command.append('--no-pub')
    subprocess.run(command, cwd=APP, env=environment, check=True)
    destination = output / 'fonts'
    destination.mkdir(exist_ok=True)
    for font in fonts:
        shutil.copyfile(font, destination / font.name)
    ready.touch()
    print(f'知余 Flutter Web 已构建至 {output}')


if __name__ == '__main__':
    main()
