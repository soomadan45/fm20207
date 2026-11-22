"""Çevrimdışı paketi üretir: python tools/build_offline.py --pyodide <acilmis pyodide-0.27.7/pyodide klasoru> --out offline_web
Pyodide dagitimi: https://github.com/pyodide/pyodide/releases/download/0.27.7/pyodide-0.27.7.tar.bz2  (acinca 'pyodide' klasoru)
Cikti klasoru herhangi bir statik sunucuyla (veya Capacitor/WebView ile) calisir; internet gerekmez."""
import argparse, glob, json, os, shutil, subprocess, sys, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY_PKGS = ["numpy", "sqlalchemy", "pydantic", "pydantic_core", "anyio", "sniffio", "annotated_types", "typing_extensions",
           "httpx", "idna", "ssl", "sqlite3", "hashlib", "openssl", "httpcore", "h11", "certifi", "distutils"]
PURE = ["fastapi==0.115.12", "starlette==0.46.2", "pyjwt", "email-validator", "dnspython", "annotated-doc", "typing-inspection", "tzdata", "idna"]


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--pyodide", required=True); ap.add_argument("--out", default="offline_web")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    shutil.rmtree(out, ignore_errors=True); os.makedirs(out + "/pyodide"); os.makedirs(out + "/bundle/wheels")
    # 1) Pyodide cekirdegi + gereken paketler (pyodide-lock.json ad->dosya eslemesini verir)
    lock = json.load(open(os.path.join(a.pyodide, "pyodide-lock.json")))
    for f in ["pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"]:
        shutil.copy(os.path.join(a.pyodide, f), out + "/pyodide/" + f)
    need, stack = set(), [n.lower().replace("_", "-") for n in PY_PKGS]
    pk = {k.lower().replace("_", "-"): v for k, v in lock["packages"].items()}
    while stack:
        n = stack.pop()
        if n in need or n not in pk: continue
        need.add(n); stack += [d.lower().replace("_", "-") for d in pk[n].get("depends", [])]
    for n in sorted(need):
        shutil.copy(os.path.join(a.pyodide, pk[n]["file_name"]), out + "/pyodide/" + pk[n]["file_name"])
    # 2) saf Python tekerlekleri (PyPI'den)
    tmp = os.path.join(out, "_w"); os.makedirs(tmp)
    subprocess.check_call([sys.executable, "-m", "pip", "download", "--no-deps", "-q", "-d", tmp] + PURE)
    wheels = []
    for w in sorted(os.listdir(tmp)):
        shutil.move(os.path.join(tmp, w), out + "/bundle/wheels/" + w); wheels.append(w)
    os.rmdir(tmp)
    # 3) uygulama kodu (testler/statik haric) -> app.zip
    with zipfile.ZipFile(out + "/bundle/app.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in glob.glob(ROOT + "/app/**/*.py", recursive=True):
            z.write(f, os.path.relpath(f, ROOT))
        z.writestr("app/static/.keep", "")      # main.py statik klasoru ister (cevrimdisi surumde icerik gerekmez)
    json.dump({"wheels": wheels}, open(out + "/bundle/manifest.json", "w"))
    # 4) sayfa + calistirici
    shutil.copy(ROOT + "/offline/fm_worker.js", out + "/fm_worker.js")
    shutil.copy(ROOT + "/offline/shim.js", out + "/shim.js")
    html = open(ROOT + "/app/static/index.html", encoding="utf-8").read().replace("<script>\n'use strict';", '<script src="shim.js"></script>\n<script>\n\'use strict\';', 1)
    assert "shim.js" in html
    open(out + "/index.html", "w", encoding="utf-8").write(html)
    os.makedirs(out + "/vendor", exist_ok=True); shutil.copy(ROOT + "/app/static/vendor/three.min.js", out + "/vendor/three.min.js")   # 3B gorunum (tembel yuklenir)
    size = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(out) for f in fs)
    print("tamam:", out, round(size / 1e6, 1), "MB")


if __name__ == "__main__":
    main()
