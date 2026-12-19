"""Locate KiCad tools. kicad_cli()/kicad_python() return an argv prefix list; run() executes."""
import os, shutil, subprocess

WIN_CLI = r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe"
WIN_PY = r"C:\Program Files\KiCad\10.0\bin\python.exe"
DOCKER_CLI = "/home/user/bin/kicad-cli"
DOCKER_PY = "/home/user/bin/kpy"


def _find(env, name, win, fallback):
    v = os.environ.get(env)
    if v:
        return v.split() if ' ' in v and not os.path.exists(v) else [v]
    w = shutil.which(name)
    if w: return [w]
    if os.path.exists(win): return [win]
    if os.path.exists(fallback): return [fallback]
    raise FileNotFoundError(f"{name} not found (set {env})")


def kicad_cli():
    return _find("PCBKIT_KICAD_CLI", "kicad-cli", WIN_CLI, DOCKER_CLI)


def kicad_python():
    return _find("PCBKIT_KICAD_PY", "kicad-python", WIN_PY, DOCKER_PY)


def run(argv, timeout=900, cwd=None):
    """-> (rc, stdout, stderr). rc=-9 on timeout."""
    try:
        p = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout, cwd=cwd)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        return -9, (e.stdout or b'').decode() if isinstance(e.stdout, bytes) else (e.stdout or ''), 'timeout'
