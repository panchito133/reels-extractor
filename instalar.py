#!/usr/bin/env python3
"""Instalador de Reels Extractor / Reels Extractor installer: crea el entorno (.venv), instala las dependencias y comprueba todo.

Uso / Usage:  python instalar.py
Se puede repetir sin problema: solo instala lo que falte.
"""
import shutil
import subprocess
import sys
import venv
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))  # i18n.py (solo stdlib) vive junto a este archivo
import i18n  # noqa: E402
from i18n import _  # noqa: E402

VENV = AQUI / ".venv"
PY_VENV = VENV / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def paso(texto):
    print(f"\n== {texto}")


def fallo(texto):
    print(_("\nERROR: {texto}", texto=texto))
    sys.exit(1)


def run(*args):
    return subprocess.run([str(a) for a in args]).returncode


def main():
    paso(_("1/4 Comprobando Python y FFmpeg"))
    if sys.version_info < (3, 10):
        fallo(_("Hace falta Python 3.10 o superior (tienes {v}). Descargalo en https://www.python.org/downloads/", v=sys.version.split()[0]))
    print(_("Python {v}: ok", v=sys.version.split()[0]))
    if shutil.which("ffmpeg"):
        print(_("ffmpeg: ok"))
    else:
        fallo(_("No encuentro FFmpeg. Instalalo y vuelve a ejecutar:\n"
                "  Windows:  winget install Gyan.FFmpeg   (luego abre una terminal nueva)\n"
                "  Mac:      brew install ffmpeg\n"
                "  Linux:    sudo apt install ffmpeg\n"
                "Si ya lo instalaste y sigue sin encontrarlo, cierra y vuelve a abrir la terminal (o el editor);\n"
                "si aun asi falla, reinicia el PC: puede que el PATH apunte a una version antigua de FFmpeg."))

    paso(_("2/4 Creando el entorno .venv"))
    if PY_VENV.exists():
        print(_("ya existe: ok"))
    else:
        venv.create(VENV, with_pip=True)
        if not PY_VENV.exists():
            fallo(_("No se pudo crear el entorno .venv."))
        print(_("creado"))

    paso(_("3/4 Instalando dependencias (puede tardar unos minutos)"))
    run(PY_VENV, "-m", "pip", "install", "--quiet", "--upgrade", "pip")
    if run(PY_VENV, "-m", "pip", "install", "--quiet", "-r", AQUI / "requirements.txt"):
        fallo(_("Fallo al instalar las dependencias (requirements.txt). Revisa los mensajes de arriba."))
    if run(PY_VENV, "-m", "pip", "install", "--quiet", "--no-deps", "faster-whisper"):
        fallo(_("Fallo al instalar faster-whisper (la transcripcion). Revisa los mensajes de arriba."))
    print(_("dependencias instaladas"))

    paso(_("4/4 Comprobacion final"))
    run(PY_VENV, AQUI / "reels.py", "doctor")

    py = r".venv\Scripts\python" if sys.platform == "win32" else ".venv/bin/python"
    print(_("\nListo. A partir de ahora ejecuta los comandos con el Python del entorno:\n\n"
            "  {py} reels.py import <tu_export_de_instagram>\n"
            "  {py} reels.py auto\n"
            "  {py} reels.py serve\n", py=py))
    if i18n.get_lang() == "en":
        print(_("Para cambiar a espanol: {py} reels.py lang es", py=py))
        print(_("Guia para pedir tus guardados a Instagram: {f}", f="EXPORT_GUIDE.md"))
    else:
        print(_("Para cambiar a ingles: {py} reels.py lang en", py=py))
        print(_("Guia para pedir tus guardados a Instagram: {f}", f="GUIA_EXPORT.md"))
    print()


if __name__ == "__main__":
    main()
