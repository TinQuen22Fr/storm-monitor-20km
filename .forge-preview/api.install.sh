#!/usr/bin/env bash
set -euo pipefail
export PYTHONUNBUFFERED=1
set +e
echo "== forge preview install =="
export HOME=/forge-state
export XDG_CACHE_HOME=/forge-state/.cache
export PIP_CACHE_DIR=/forge-state/.cache/pip
echo "-- diagnostic /forge-state --"
id || true
ls -ld /forge-state 2>&1 || true
if ! ( mkdir -p /forge-state/.cache/pip && touch /forge-state/.forge-write-test ) 2>/dev/null; then
  echo "ERREUR: /forge-state n'est pas inscriptible par $(id -u):$(id -g)."
  echo "        Proprietaire actuel : $(stat -c '%U:%G (%u:%g)' /forge-state 2>/dev/null)."
  echo "        Cause : le wrapper forge-preview deploye en prod n'applique pas le chown -R du STATEDIR."
  echo "        Action : deployer la version a jour de deploy/docker/forge-preview (chown -R + --user)."
  exit 13
fi
rm -f /forge-state/.forge-write-test 2>/dev/null || true
cd backend
echo "-- python du conteneur --"
python3 --version || true
echo "-- creation / reutilisation du venv --"
if [ ! -x /forge-state/venv/bin/python ]; then
  python3 -m venv /forge-state/venv || { echo "ERREUR: creation du venv impossible"; exit 1; }
fi
/forge-state/venv/bin/python --version
echo "-- mise a niveau de pip --"
/forge-state/venv/bin/python -u -m ensurepip --upgrade 2>/dev/null || true
/forge-state/venv/bin/python -u -m pip install --upgrade --progress-bar off pip setuptools wheel || { echo "ERREUR: mise a niveau de pip impossible"; exit 1; }
echo "-- installation des dependances (requirements.txt) --"
/forge-state/venv/bin/python -u -m pip install --progress-bar off -r requirements.txt
rc=$?
if [ "$rc" -ne 0 ]; then echo "ERREUR: pip install -r requirements.txt a echoue (code $rc)"; exit "$rc"; fi
echo "-- enregistrement du marqueur d'installation --"
if [ -f requirements.txt ]; then
  _req_hash=$(sha256sum requirements.txt | cut -d" " -f1)
else
  _req_hash="no-reqs"
fi
printf "%s\n" "$_req_hash" > /forge-state/venv/.forge-installed 2>/dev/null || true
echo "== installation terminee avec succes =="
