#!/bin/zsh

cd -- "${0:A:h}" || exit 1

for python in "$PWD/.venv/bin/python" /opt/anaconda3/bin/python "$(command -v python3)"; do
  [[ -x "$python" ]] || continue
  for dependencies in "${PYTHONPATH:-}" "$PWD/.deps${PYTHONPATH:+:$PYTHONPATH}"; do
    if PYTHONPATH="$dependencies" "$python" -c 'import sys; assert sys.version_info >= (3, 12); import remi.__main__' 2>/dev/null; then
      export PYTHONPATH="$dependencies"
      exec "$python" scripts/launch_macos.py
    fi
  done
done

message='未找到可运行知余的 Python 环境。请检查项目依赖是否已安装。'
print -u2 -- "$message"
/usr/bin/osascript -e 'on run argv' -e 'display alert "知余启动失败" message (item 1 of argv) as critical' -e 'end run' "$message"
exit 1
