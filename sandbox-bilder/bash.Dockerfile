# Sandbox-Image für Aufgaben im Terminal (bash). Grundlage ist dasselbe Python wie in python.Dockerfile, damit
# python3, pip und venv im Terminal dieselbe Fassung zeigen; dazu die üblichen Befehle einer Linux-Shell. Der
# Sandbox-Dienst startet es wie die anderen: fremder Nutzer (nobody), ohne Netz, nur lesend, ein frischer Container
# je Lauf. Jeder Lauf beginnt also bei null in einem leeren /tmp; was eine Aufgabe braucht, legt sie selbst an.
FROM python:3.15-slim

RUN apt-get update \
 && apt-get install --yes --no-install-recommends git tree file procps less nano zip unzip bc \
 && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
# ohne Netz: pip soll sofort mit seiner echten Meldung scheitern statt minutenlang neu zu versuchen
ENV PIP_RETRIES=0
ENV PIP_TIMEOUT=2
ENV PIP_DISABLE_PIP_VERSION_CHECK=1
ENV GIT_CONFIG_NOSYSTEM=1
ENV LANG=C.UTF-8

WORKDIR /tmp
CMD ["bash", "-c", "echo codeschmiede-sandbox:bash bereit"]
