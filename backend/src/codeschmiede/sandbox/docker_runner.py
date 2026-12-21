"""DockerRunner -- startet je Lauf einen frischen, abgeschotteten Container.

Läuft ausschließlich im Sandbox-Dienst; das Backend hat keinen
Docker-Zugang. Der Code kommt über stdin in den Container, es gibt
keinen Mount. Das funktioniert auch dann, wenn der Dienst selbst in
einem Container mit dem Docker-Socket des Hosts läuft.

Härtung je Lauf:
- kein Netz
- nur-lesendes Dateisystem mit kleinem tmpfs
- alle Capabilities entzogen, keine Rechteerhöhung
- unprivilegierter Nutzer
- Speicher ohne Swap, Grenzen für CPU, Prozesse und offene Dateien

Die Laufzeitgrenze setzt `timeout` im Container. Hält der Container
trotzdem länger (Startzeit eingerechnet), beendet der Dienst ihn über
seinen Namen. Die Ausgabe ist auf eine Höchstmenge begrenzt; wer mehr
schreibt, wird abgebrochen.
"""

import logging
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass
from typing import IO

from .laufzeiten import grundsprache
from .result import RunLimits, RunResult
from .runner import SandboxFehler

logger = logging.getLogger("codeschmiede.sandbox")


# Wie jede Sprache ihr Programm von stdin liest (je Laufzeit nach ihrer Sprache, "php-8.3" wie "php"). PHP meldet
# Warnungen und Fehler auf stderr, ohne HTML, und schreibt kein eigenes Protokoll.
SPRACHBEFEHLE: dict[str, tuple[str, ...]] = {
    "python": ("python", "-"),
    "javascript": ("node", "-"),
    "php": ("php", "-d", "display_errors=stderr", "-d", "html_errors=0", "-d", "log_errors=0"),
    # Terminal: erst das ganze Skript lesen, dann ausführen. So liest kein Befehl darin (python3, cat) den Rest des
    # Skripts als seine Eingabe; Meldungen heißen wie im Terminal "bash: line 2: ...".
    "bash": ("bash", "-c", 'exec bash -c "$(cat)" bash'),
}

# Größe des beschreibbaren /tmp je Sprache. Im Terminal legen Aufgaben Dateien und eine virtuelle Umgebung an (python3
# -m venv mit pip braucht rund 20 MB); die übrigen Sprachen kommen mit wenig aus.
TMPFS_MB: dict[str, int] = {"bash": 96}
TMPFS_VORGABE_MB = 16

# Datengrenze je Prozess (RLIMIT_DATA): wirkt auch ohne Speicher-cgroup (Raspberry Pi OS startet mit
# cgroup_disable=memory, dann verwirft Docker --memory). Node reserviert beim Start rund 400 MB beschreibbaren
# Adressraum für seinen Code und braucht darum mindestens 512 MB; die übrigen Sprachen bekommen die Speichergrenze.
MINDEST_DATEN_MB: dict[str, int] = {"javascript": 512}

# Exit-Code von `timeout`, wenn die Laufzeitgrenze griff. 137 (SIGKILL) heißt
# fast immer Speichergrenze; die gemessene Laufzeit enthält die Startzeit des
# Containers und taugt nicht zur Unterscheidung.
TIMEOUT_EXIT = 124
KILL_EXIT = 137
# Docker selbst ist gescheitert (etwa kein Speicher für den Start): der Container kann angelegt, aber nie gestartet sein
DOCKER_FEHLER_EXIT = 125
NOBODY = "65534:65534"


@dataclass(frozen=True)
class Sprachbild:
    image: str
    befehl: tuple[str, ...]
    mindest_daten_mb: int = 0
    tmpfs_mb: int = TMPFS_VORGABE_MB


class _BegrenzterLeser(threading.Thread):
    """Liest einen Datenstrom bis zur Höchstmenge und verwirft den Rest,
    damit der Container nie an einer vollen Pipe hängt."""

    def __init__(self, strom: IO[bytes], max_bytes: int):
        super().__init__(daemon=True)
        self.strom = strom
        self.max_bytes = max_bytes
        self.teile: list[bytes] = []
        self.gelesen = 0
        self.ueberlauf = False

    def run(self) -> None:
        while chunk := self.strom.read(65536):
            frei = self.max_bytes - self.gelesen
            if frei > 0:
                self.teile.append(chunk[:frei])
            self.gelesen += len(chunk)
            if self.gelesen > self.max_bytes:
                self.ueberlauf = True

    def text(self) -> str:
        return b"".join(self.teile).decode("utf-8", errors="replace")


class DockerRunner:
    def __init__(
        self,
        bilder: dict[str, str],
        max_ausgabe_bytes: int = 1_000_000,
        startzeit_sekunden: float = 20,
        docker: str = "docker",
    ):
        self.bilder = {
            name: Sprachbild(image=image, befehl=SPRACHBEFEHLE[grundsprache(name)],
                             mindest_daten_mb=MINDEST_DATEN_MB.get(grundsprache(name), 0),
                             tmpfs_mb=TMPFS_MB.get(grundsprache(name), TMPFS_VORGABE_MB))
            for name, image in bilder.items()
            if grundsprache(name) in SPRACHBEFEHLE
        }
        self.max_ausgabe_bytes = max_ausgabe_bytes
        # Zeit für den Containerstart, die über die Laufzeitgrenze hinaus
        # erlaubt ist, bevor der Dienst hart beendet (Host-abhängig).
        self.startzeit_sekunden = startzeit_sekunden
        self.docker = docker
        self._speicher_cgroup: bool | None = None

    @property
    def speicher_cgroup(self) -> bool:
        """Ob der Docker-Daemon Speichergrenzen per cgroup durchsetzt. Ohne sie verwirft er --memory mit einer Warnung,
        die sonst in jeder Ausgabe stünde; dann bleibt die Datengrenze je Prozess (`--ulimit data`), die immer gilt.

        Gemerkt wird nur eine Antwort von Docker. Antwortet er nicht (etwa gleich nach dem Neustart des Rechners, wenn
        der Daemon noch hochfährt), gilt für diesen Lauf die Datengrenze allein, und der nächste Lauf fragt neu. Früher
        galt "unbekannt" bis zum nächsten Neustart als "geht", und jede Ausgabe trug die Warnung von Docker (HELF-501)."""
        if self._speicher_cgroup is None:
            try:
                antwort = subprocess.run([self.docker, "info", "--format", "{{.MemoryLimit}}"],
                                         capture_output=True, text=True, timeout=15, check=False)
            except (OSError, subprocess.TimeoutExpired):
                logger.warning("Docker antwortet nicht auf die Frage nach Speichergrenzen; dieser Lauf hat nur die "
                               "Datengrenze je Prozess, der nächste fragt neu")
                return False
            wert = antwort.stdout.strip()
            if antwort.returncode != 0 or wert not in ("true", "false"):
                logger.warning("Docker meldet nicht, ob er Speichergrenzen durchsetzt (%s); der nächste Lauf fragt neu",
                               (antwort.stderr or wert).strip()[:200])
                return False
            self._speicher_cgroup = wert == "true"
            if not self._speicher_cgroup:
                logger.warning("Docker setzt keine Speichergrenzen durch (Speicher-cgroup aus); es gilt nur die "
                               "Datengrenze je Prozess")
        return self._speicher_cgroup

    @property
    def sprachen(self) -> list[str]:
        return sorted(self.bilder)

    def run_code(
        self, code: str, sprache: str, limits: RunLimits | None = None
    ) -> RunResult:
        limits = limits or RunLimits()
        bild = self.bilder.get(sprache)
        if bild is None:
            raise SandboxFehler(f"Für die Sprache '{sprache}' gibt es kein Sandbox-Image")

        name = f"cs-lauf-{uuid.uuid4().hex[:16]}"
        start = time.perf_counter()
        try:
            proc = subprocess.Popen(
                self._befehl_bauen(name, bild, limits),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except OSError as fehler:
            raise SandboxFehler(f"Docker lässt sich nicht starten ({self.docker}): {fehler}") from fehler
        assert proc.stdin and proc.stdout and proc.stderr
        aus = _BegrenzterLeser(proc.stdout, self.max_ausgabe_bytes)
        err = _BegrenzterLeser(proc.stderr, self.max_ausgabe_bytes)
        aus.start()
        err.start()
        try:
            proc.stdin.write(code.encode("utf-8"))
            proc.stdin.close()
        except BrokenPipeError:
            pass

        frist = time.monotonic() + limits.timeout_sekunden + self.startzeit_sekunden
        hart_beendet = False
        while True:
            try:
                proc.wait(timeout=0.05)
                break
            except subprocess.TimeoutExpired:
                if aus.ueberlauf or err.ueberlauf or time.monotonic() > frist:
                    hart_beendet = time.monotonic() > frist
                    self._beende(name)
                    proc.kill()
                    proc.wait()
                    break
        aus.join(timeout=5)
        err.join(timeout=5)
        laufzeit_ms = (time.perf_counter() - start) * 1000

        exit_code = proc.returncode
        if exit_code == DOCKER_FEHLER_EXIT and not hart_beendet:
            # `--rm` räumt nur Container weg, die gelaufen sind; ein nie gestarteter bliebe als "Created" liegen
            self._beende(name)
        gekuerzt = aus.ueberlauf or err.ueberlauf
        stderr = err.text()
        if exit_code == KILL_EXIT and not gekuerzt and not hart_beendet:
            stderr += (
                f"\nAbgebrochen: Speichergrenze von {limits.memory_mb} MB "
                "überschritten oder Prozess hart beendet."
            )
        return RunResult(
            stdout=aus.text(),
            stderr=stderr,
            exit_code=exit_code,
            laufzeit_ms=laufzeit_ms,
            timeout=hart_beendet or exit_code == TIMEOUT_EXIT,
            gekuerzt=gekuerzt,
        )

    def _befehl_bauen(self, name: str, bild: Sprachbild, limits: RunLimits) -> list[str]:
        daten = max(limits.memory_mb, bild.mindest_daten_mb) * 1024 * 1024
        return [
            self.docker, "run", "--rm", "-i",
            "--name", name,
            "--network=none",
            "--read-only",
            "--tmpfs", f"/tmp:rw,nosuid,nodev,size={bild.tmpfs_mb}m,mode=1777",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--user", NOBODY,
            *([f"--memory={limits.memory_mb}m", f"--memory-swap={limits.memory_mb}m"] if self.speicher_cgroup else []),
            "--ulimit", f"data={daten}:{daten}",
            f"--cpus={limits.cpus}",
            "--pids-limit=64",
            "--ulimit", "nofile=64:64",
            "--workdir", "/tmp",
            "--env", "HOME=/tmp",
            bild.image,
            "timeout", "-k", "1", f"{limits.timeout_sekunden}s",
            *bild.befehl,
        ]

    def _beende(self, name: str) -> None:
        """Entfernt den Container nach Zeit- oder Ausgabeüberschreitung oder wenn Docker ihn nicht starten konnte. Unter hoher Last antwortet Docker
        manchmal nicht rechtzeitig; das darf die Prüfung nicht umwerfen. Der Container endet ohnehin durch sein
        eigenes `timeout` und wird dann durch `--rm` entfernt."""
        try:
            subprocess.run(
                [self.docker, "rm", "-f", name],
                capture_output=True,
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            logger.warning("Container %s ließ sich nicht sofort entfernen; er endet durch seine Zeitgrenze", name)
