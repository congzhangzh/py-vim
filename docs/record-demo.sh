#!/usr/bin/env bash
# Record a README demo (docs/<name>.tape) of py-vim in a container, so nothing of the machine
# Adapted from py-htop's docs/record-demo.sh @ 133933a.
# that records it shows: host `demo-box`, user `demo`, py-vim built from this checkout (stamped
# as release.yml stamps it), made-up files (docs/demo/files/). vhs (https://github.com/charmbracelet/vhs)
# runs here, in a clean environment, and its shell is a podman exec into the box (checked to be
# demo@demo-box before recording), so the recording holds only the box and
# py-vim, not the recorder, and nothing of this machine can be on the recording.
# Needs podman, vhs (with ttyd and ffmpeg). A version that exists is never overwritten: bump
# `Output` in the tape.
#   docs/record-demo.sh docs/<name>.tape [--check DIR]   (--check: write into DIR, not docs/)
set -euo pipefail
cd "$(dirname "$0")/.."
tape=${1:?usage: docs/record-demo.sh docs/<name>.tape [--check DIR]}
dest=docs
[ "${2:-}" = --check ] && dest=${3:?--check needs a folder}
out=$(sed -n 's#^Output ##p' "$tape")
[ ! -e "$dest/$out" ] || { echo "record-demo: $dest/$out exists; bump Output in the tape" >&2; exit 1; }
work=${PY_VIM_DEMO_WORK:-$HOME/tmp/py-vim/demo}
rm -rf "$work/ctx" "$work/src" "$work/home" && mkdir -p "$work/ctx/wheel" "$work/src" "$work/home" "$work/out"
git ls-files -co --exclude-standard -z | tar -c --null -T - | tar -x -C "$work/src"
commit=$(git rev-parse HEAD)
(cd "$work/src" && uv version --frozen "$(date -u +%Y%m%d).0" >/dev/null &&
    printf 'COMMIT = "%s"\nVERSION = ""\n' "$commit" > src/py_vim/_build.py)
uv build -q --wheel -o "$work/ctx/wheel" "$work/src"
cp -r docs/demo/Containerfile docs/demo/files "$work/ctx/"
podman build -q -t py-vim-demo "$work/ctx" >/dev/null
box=py-vim-demo-box
podman rm -f "$box" >/dev/null 2>&1 || true
trap 'podman rm -f "$box" >/dev/null 2>&1 || true' EXIT
podman run -d --name "$box" --hostname demo-box --network none py-vim-demo >/dev/null
sleep 1
# The recorder's shell IS the box's: vhs starts "bash", found first in $work/bin, and that is
# podman exec into the box (podman alone gets the real HOME, where its storage is). If the exec
# fails the session ends: no shell of this machine is ever on the recording. vhs's own bash
# arguments are dropped: the box's bash reads its .bashrc (prompt demo@demo-box, no history).
mkdir -p "$work/bin"
printf '#!/bin/bash\nHOME=%q exec %q exec -it -u demo -w /home/demo -e LANG=C.UTF-8 -e TERM=xterm-256color %q bash\n' \
    "$HOME" "$(command -v podman)" "$box" > "$work/bin/bash"
chmod +x "$work/bin/bash"
podman exec -u demo "$box" sh -c 'test "$(hostname)" = demo-box && test "$(id -un)" = demo' \
    || { echo "record-demo: the box's shell is not demo@demo-box" >&2; exit 1; }
# vhs takes relative paths only: it runs in $work, writing into out/
sed -e "s#^Output .*#Output out/$out#" -e "s#^Screenshot #Screenshot out/#" "$tape" > "$work/tape.tape"
(cd "$work" && env -i HOME="$work/home" TERM=xterm-256color LANG=C.UTF-8 \
    PATH="$work/bin:/usr/local/bin:/usr/bin:/bin" XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-}" vhs tape.tape)
mkdir -p "$dest"
cp -n "$work/out/$out" "$dest/$out"
[ -e "$work/out/${out%.gif}.png" ] && cp -n "$work/out/${out%.gif}.png" "$dest/"
echo "recorded $dest/$out (commit ${commit:0:10})"
