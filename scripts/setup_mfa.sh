#!/usr/bin/env bash
# Optional: install Montreal Forced Aligner (MFA) for more precise word timing.
#
# MFA ships Kaldi binaries and is only distributed via conda, so it lives in its
# own conda env ("mfa") instead of the backend's pip virtualenv. The backend
# finds it automatically (see ALIGNER / MFA_COMMAND in backend/app/config.py).
#
#   ./scripts/setup_mfa.sh            # English models (default)
#   MFA_MODELS="english_mfa" ./scripts/setup_mfa.sh
set -euo pipefail

ENV_NAME="${MFA_ENV_NAME:-mfa}"
MODELS="${MFA_MODELS:-english_mfa}"
# G2P models generate pronunciations for words missing from the dictionary
# (product names, acronyms, numerals).
G2P_MODELS="${MFA_G2P_MODELS:-english_us_mfa}"

find_conda() {
  if command -v conda >/dev/null 2>&1; then command -v conda; return; fi
  for root in "$HOME/miniforge3" "$HOME/mambaforge" "$HOME/miniconda3" "$HOME/anaconda3" \
              "/opt/homebrew/Caskroom/miniforge/base" "/usr/local/Caskroom/miniforge/base"; do
    if [ -x "$root/bin/conda" ]; then echo "$root/bin/conda"; return; fi
  done
}

CONDA="$(find_conda || true)"
if [ -z "$CONDA" ]; then
  if ! command -v brew >/dev/null 2>&1; then
    echo "!! conda not found and Homebrew is unavailable."
    echo "   Install Miniforge from https://github.com/conda-forge/miniforge and re-run."
    exit 1
  fi
  echo "==> Installing Miniforge (conda) via Homebrew"
  brew install --cask miniforge
  CONDA="$(find_conda)"
fi
echo "==> Using conda: $CONDA"

if "$CONDA" env list | awk '{print $1}' | grep -qx "$ENV_NAME"; then
  echo "==> conda env '$ENV_NAME' already exists"
else
  echo "==> Creating conda env '$ENV_NAME' with montreal-forced-aligner (a few minutes)"
  "$CONDA" create -y -n "$ENV_NAME" -c conda-forge montreal-forced-aligner
fi

ENV_PREFIX="$("$CONDA" run -n "$ENV_NAME" python -c 'import sys; print(sys.prefix)')"
MFA="$ENV_PREFIX/bin/mfa"
echo "==> MFA: $MFA ($("$MFA" version))"

for model in $MODELS; do
  echo "==> Downloading acoustic model + dictionary: $model"
  "$MFA" model download acoustic "$model" || true
  "$MFA" model download dictionary "$model" || true
done

for model in $G2P_MODELS; do
  echo "==> Downloading G2P model: $model"
  "$MFA" model download g2p "$model" || true
done

echo ""
echo "MFA is ready. The backend picks it up automatically (ALIGNER=auto)."
echo "To point at it explicitly: MFA_COMMAND=$MFA"
