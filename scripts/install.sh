#!/usr/bin/env sh
# Installs R.U.B.A.I on Linux or macOS and adds the `rubai` command.
#
#   sh scripts/install.sh
#
# Then open a new terminal and run:  rubai start
# Running it again is safe: it only updates what is needed.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
VENV="$ROOT/.venv"
BIN="$HOME/.local/bin"

echo
echo "  R.U.B.A.I installer"
echo

if [ ! -x "$VENV/bin/python" ]; then
    echo "  > Creating the Python environment (.venv)"
    python3 -m venv "$VENV"
fi

echo "  > Installing the dependencies (this can take a few minutes the first time)"
"$VENV/bin/python" -m pip install --quiet --upgrade pip
"$VENV/bin/python" -m pip install --quiet -r "$ROOT/requirements.txt"
"$VENV/bin/python" -m pip install --quiet --no-deps -e "$ROOT"

mkdir -p "$BIN"
ln -sf "$VENV/bin/rubai" "$BIN/rubai"

echo
echo "  Done. Run:  rubai start"
case ":$PATH:" in
    *":$BIN:"*) ;;
    *) echo "  ($BIN is not in your PATH yet: add it to your shell profile.)" ;;
esac
echo
