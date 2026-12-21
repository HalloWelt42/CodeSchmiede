"""Das Terminal (bash) in der echten Sandbox: frischer Container je Lauf, Python mit pip und venv, kein Netz."""

import shutil
import subprocess

import pytest

from codeschmiede.sandbox.ausfuehrung import ausfuehren
from codeschmiede.sandbox.docker_runner import DockerRunner
from codeschmiede.sandbox.laufzeiten import abbild
from codeschmiede.sandbox.result import RunLimits

BILD = abbild("bash")
braucht_terminal = pytest.mark.skipif(
    shutil.which("docker") is None
    or subprocess.run(["docker", "image", "inspect", BILD], capture_output=True).returncode != 0,
    reason=f"Abbild {BILD} fehlt (scripts/build-sandbox.sh)")

GRENZEN = RunLimits(timeout_sekunden=20)


@pytest.fixture(scope="module")
def runner():
    return DockerRunner({"bash": BILD})


def lauf(runner, code):
    return ausfuehren(runner, code, "bash", "", GRENZEN)


@braucht_terminal
def test_befehle_dateien_und_python(runner):
    a = lauf(runner, "mkdir projekt\ncd projekt\nprintf 'print(2 + 3)\\n' > rechnen.py\nls\npython3 rechnen.py\npwd")
    assert a.fehler is None and a.ausgabe == "rechnen.py\n5\n/tmp/projekt\n"


@braucht_terminal
def test_jeder_lauf_beginnt_bei_null(runner):
    lauf(runner, "touch uebrig.txt")
    assert lauf(runner, "ls -A | wc -l").ausgabe.strip() == "0"


@braucht_terminal
def test_python3_liest_nicht_den_rest_des_skripts(runner):
    assert lauf(runner, "python3\necho weiter").ausgabe == "weiter\n"


@braucht_terminal
def test_venv_mit_pip_passt_hinein(runner):
    a = lauf(runner, "python3 -m venv .venv\n. .venv/bin/activate\npip --version | cut -d' ' -f1")
    assert a.fehler is None and a.ausgabe == "pip\n"


@braucht_terminal
def test_meldung_wie_im_terminal_mit_zeile(runner):
    a = lauf(runner, "echo vorher\nnichtda")
    assert a.fehler == "bash: line 2: nichtda: command not found" and a.fehlerzeile == 2 and a.ausgabe == "vorher\n"


@braucht_terminal
def test_ohne_netz_scheitert_pip_sofort(runner):
    a = lauf(runner, "pip install requests")
    assert a.fehler is not None and "requests" in a.fehler and not a.zeitueberschreitung
