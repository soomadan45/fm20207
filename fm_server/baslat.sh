#!/usr/bin/env bash
# FM 2027 Online - yerel online sunucu (Mac/Linux)
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "Python 3.11+ gerekli"; exit 1; }
[ -d .venv ] || python3 -m venv .venv || exit 1
. .venv/bin/activate
pip install -q -r requirements.txt || exit 1
[ -f .secret ] || python3 -c "import secrets;print(secrets.token_hex(32))" > .secret
export FM_SECRET_KEY="$(cat .secret)"
echo "Tarayicida ac: http://127.0.0.1:8000  (telefon: http://BILGISAYAR-IP:8000, ayni Wi-Fi)"
python -m app.worker & WPID=$!
trap 'kill $WPID 2>/dev/null' EXIT
uvicorn app.main:app --host 0.0.0.0 --port 8000
