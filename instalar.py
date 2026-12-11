#!/usr/bin/env python3
"""Instalador de Reels Extractor: crea el entorno (.venv), instala las dependencias y comprueba todo.

Uso:  python instalar.py
Se puede repetir sin problema: solo instala lo que falte.
"""
import shutil
import subprocess
import sys
import venv
from pathlib import Path

AQUI = Path(__file__).resolve().parent
VENV = AQUI / ".venv"
PY_VENV = VENV / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def paso(texto):
    print(f"\n== {texto}")


def fallo(texto):
    print(f"\nERROR: {texto}")
    sys.exit(1)


def run(*args):
    return subprocess.run([str(a) for a in args]).returncode


def main():
    paso("1/4 Comprobando Python y FFmpeg")
    if sys.version_info < (3, 10):
        fallo(f"Hace falta Python 3.10 o superior (tienes {sys.version.split()[0]}). Descargalo en https://www.python.org/downloads/")
    print(f"Python {sys.version.split()[0]}: ok")
    if shutil.which("ffmpeg"):
        print("ffmpeg: ok")
    else:
        fallo("No encuentro FFmpeg. Instalalo y vuelve a ejecutar:\n"
              "  Windows:  winget install Gyan.FFmpeg   (luego abre una terminal nueva)\n"
              "  Mac:      brew install ffmpeg\n"
              "  Linux:    sudo apt install ffmpeg\n"
              "Si ya lo instalaste y sigue sin encontrarlo, cierra y vuelve a abrir la terminal (o el editor);\n"
              "si aun asi falla, reinicia el PC: puede que el PATH apunte a una version antigua de FFmpeg.")

    paso("2/4 Creando el entorno .venv")
    if PY_VENV.exists():
        print("ya existe: ok")
    else:
        venv.create(VENV, with_pip=True)
        if not PY_VENV.exists():
            fallo("No se pudo crear el entorno .venv.")
        print("creado")

    paso("3/4 Instalando dependencias (puede tardar unos minutos)")
    run(PY_VENV, "-m", "pip", "install", "--quiet", "--upgrade", "pip")
    if run(PY_VENV, "-m", "pip", "install", "--quiet", "-r", AQUI / "requirements.txt"):
        fallo("Fallo al instalar las dependencias (requirements.txt). Revisa los mensajes de arriba.")
    if run(PY_VENV, "-m", "pip", "install", "--quiet", "--no-deps", "faster-whisper"):
        fallo("Fallo al instalar faster-whisper (la transcripcion). Revisa los mensajes de arriba.")
    print("dependencias instaladas")

    paso("4/4 Comprobacion final")
    run(PY_VENV, AQUI / "reels.py", "doctor")

    py = r".venv\Scripts\python" if sys.platform == "win32" else ".venv/bin/python"
    print(f"""
Listo. A partir de ahora ejecuta los comandos con el Python del entorno:

  {py} reels.py import <tu_export_de_instagram>
  {py} reels.py auto
  {py} reels.py serve

Guia para pedir tus guardados a Instagram: GUIA_EXPORT.md
""")


if __name__ == "__main__":
    main()
