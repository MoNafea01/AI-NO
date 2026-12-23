"""Builds ``installer/dist/AI-NO-Setup-<version>.exe`` on Windows.

    python installer/build.py            # needs Inno Setup 6 and the built web UI
    python installer/build.py --no-setup # only the folder that would be installed

The folder holds a private Python, the libraries of ``requirements.txt`` and the app.
PyTorch is left out: the app downloads it (``app/services/torch_setup.py``).
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "src"
BUILD, DIST = HERE / "build", HERE / "dist"
APP = BUILD / "AI-NO"

PYTHON = "3.12.10"
PYTHON_URL = f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-amd64.zip"
PYTHON_SHA256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"
# Read by python.exe instead of PYTHONPATH and the registry, so nothing on the computer gets in.
# The usual last line, "import site", would add the libraries of the user's own Python 3.12.
PATHS = "python312.zip\n.\nLib\\site-packages\n..\n"


def version() -> str:
    text = (SRC / "app" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'^__version__ = "(.+?)"', text, re.M)[1]


def lock() -> None:
    """Write ``requirements.txt`` with the versions that the server uses too.  Needs uv."""
    BUILD.mkdir(exist_ok=True)
    tested = (SRC / "requirements.txt").read_text(encoding="utf-8")
    known = BUILD / "constraints.txt"
    known.write_text(re.sub(r"\[.*?\]", "", tested), encoding="utf-8")  # extras are not allowed
    target = ["--python-platform", "windows", "--python-version", "3.12"]
    command = ["uv", "pip", "compile", "--quiet", "--no-annotate", "--no-header", *target]
    files = ["requirements.in", "-c", "build/constraints.txt", "-o", "requirements.txt"]
    subprocess.run([*command, *files], cwd=HERE, check=True)


def add_python() -> None:
    archive = BUILD / PYTHON_URL.rsplit("/", 1)[1]
    if not archive.exists():
        print(f"Downloading {PYTHON_URL}")
        urllib.request.urlretrieve(PYTHON_URL, archive)
    found = hashlib.sha256(archive.read_bytes()).hexdigest()
    if found != PYTHON_SHA256:
        archive.unlink()
        sys.exit(f"{archive.name} is not the expected file: its SHA-256 is {found}")
    with zipfile.ZipFile(archive) as file:
        file.extractall(APP / "python")
    (APP / "python" / "python312._pth").write_text(PATHS, encoding="ascii")


def add_libraries() -> None:
    target = APP / "python" / "Lib" / "site-packages"
    platform = ["--platform", "win_amd64", "--python-version", "3.12", "--only-binary", ":all:"]
    platform += ["--no-binary", "proxy-tools"]  # a few lines of Python without a wheel
    pip = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-deps"]
    subprocess.run(
        [*pip, "--no-compile", *platform, "--target", target, "-r", HERE / "requirements.txt"],
        check=True,
    )
    for tests in [*target.rglob("tests"), *target.rglob("__pycache__")]:
        if tests.is_dir():
            shutil.rmtree(tests)
    shutil.rmtree(target / "bin", ignore_errors=True)


SERVER_LIBRARIES = ("asyncpg", "psycopg2", "celery", "redis", "jose", "bcrypt", "slowapi")


def check_no_server_code() -> None:
    """What a user installs holds nothing that only the server needs."""
    text = "".join(f.read_text("utf-8") for f in (APP / "app").rglob("*.py"))
    imported = set(re.findall(r"^\s*(?:from|import) (\w+)", text, re.M))
    libraries = {p.name for p in (APP / "python" / "Lib" / "site-packages").iterdir()}
    found = (imported | libraries) & {"server", *SERVER_LIBRARIES}
    found |= {str(p.relative_to(APP)) for p in (APP / "app").rglob(".env*")}
    if found or (APP / "server").exists():
        sys.exit(f"Server code got into the installer: {', '.join(sorted(found)) or 'server'}")


def add_app() -> None:
    if not (SRC / "app" / "web" / "index.html").is_file():
        sys.exit("Build the web UI first: npm run build in src/web")
    skip = shutil.ignore_patterns("__pycache__", "saved", "*.env")
    shutil.copytree(SRC / "app", APP / "app", ignore=skip)
    shutil.copy(HERE / "aino.ico", APP)
    # Compiled here, as the folder may be read-only where it is installed, and starts faster.
    python = APP / "python" / "python.exe"
    # Unchecked: installing can change a file's time a little, and Python would compile it again.
    mode = ["--invalidation-mode", "unchecked-hash"]
    subprocess.run([python, "-m", "compileall", "-q", "-j", "0", *mode, APP], check=False)


def add_licenses() -> None:
    """Of AI-NO and of what is built into its web UI.  The Python libraries bring their own."""
    for name in ("LICENSE", "LICENSE-MIT.txt"):
        text = (HERE.parent / name).read_text(encoding="utf-8")
        # With a byte order mark, by which Inno Setup and older editors know the encoding.
        (APP / name).with_suffix(".txt").write_text(text, encoding="utf-8-sig")

    npm = [shutil.which("npm") or sys.exit("Install Node.js first"), "ls", "--omit=dev", "--all"]
    listed = subprocess.run(
        [*npm, "--parseable"], cwd=SRC / "web", capture_output=True, text=True, check=True
    )
    parts = []
    for folder in sorted({Path(line) for line in listed.stdout.splitlines()[1:]}):
        package = json.loads((folder / "package.json").read_text(encoding="utf-8"))
        texts = [f.read_text("utf-8") for f in sorted(folder.glob("LICEN[CS]E*"))]
        about = f"{package['name']} {package['version']} ({package['license']})"
        parts.append("\n\n".join([about, *texts]))
    (APP / "LICENSES-WEB.txt").write_text(f"\n\n{'=' * 80}\n\n".join(parts), encoding="utf-8-sig")


def check_paths() -> None:
    """The installed Python finds libraries only in its own folder."""
    code = "import sys; print(*sys.path, sep='\\n')"
    command = [APP / "python" / "python.exe", "-c", code]
    found = subprocess.run(command, capture_output=True, text=True, check=True).stdout.splitlines()
    if outside := [p for p in found if not Path(p).resolve().is_relative_to(APP)]:
        sys.exit(f"The installed Python also looks in {', '.join(outside)}")


def find_inno() -> str:
    folders = [os.environ.get(v, "") for v in ("ProgramFiles(x86)", "ProgramFiles")]
    folders.append(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"))
    places = [Path(f, "Inno Setup 6", "ISCC.exe") for f in folders if f]
    found = shutil.which("iscc") or next((str(p) for p in places if p.is_file()), None)
    return found or sys.exit("Install Inno Setup 6 first: https://jrsoftware.org/isdl.php")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-setup", action="store_true", help="stop before making the .exe")
    parser.add_argument("--lock", action="store_true", help="only renew requirements.txt")
    args = parser.parse_args()
    if args.lock:
        return lock()
    inno = None if args.no_setup else find_inno()

    if APP.exists():
        shutil.rmtree(APP)
    APP.mkdir(parents=True)
    add_python()
    check_paths()
    add_libraries()
    add_app()
    add_licenses()
    check_no_server_code()
    size = sum(f.stat().st_size for f in APP.rglob("*") if f.is_file())
    print(f"{APP}: {size / 1e6:.0f} MB")
    if inno:
        subprocess.run([inno, "/Qp", f"/DVersion={version()}", HERE / "aino.iss"], check=True)
        for file in DIST.glob("*.exe"):
            print(f"{file}: {file.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
