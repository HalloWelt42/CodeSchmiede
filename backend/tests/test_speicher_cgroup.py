"""Frage nach Speichergrenzen der Sandbox ohne Docker (HELF-501)."""
from codeschmiede.sandbox.result import RunLimits


def test_speicher_cgroup_ohne_antwort_nicht_gemerkt(monkeypatch):
    """HELF-501: Antwortet Docker nicht, übergibt der Lauf kein --memory und der nächste fragt neu."""
    import subprocess

    from codeschmiede.sandbox import docker_runner
    from codeschmiede.sandbox.docker_runner import DockerRunner

    antworten = [subprocess.TimeoutExpired("docker", 15),
                 subprocess.CompletedProcess(["docker"], 1, stdout="", stderr="Cannot connect"),
                 subprocess.CompletedProcess(["docker"], 0, stdout="false\n", stderr="")]

    def frage(*args, **kwargs):
        a = antworten.pop(0)
        if isinstance(a, BaseException):
            raise a
        return a

    monkeypatch.setattr(docker_runner.subprocess, "run", frage)
    runner = DockerRunner({"python": "bild-py"})
    assert runner.speicher_cgroup is False and runner._speicher_cgroup is None
    befehl = runner._befehl_bauen("lauf", runner.bilder["python"], RunLimits())
    assert not any(a.startswith("--memory") for a in befehl)
    assert runner._speicher_cgroup is None
    assert runner.speicher_cgroup is False and runner._speicher_cgroup is False
    assert not antworten
