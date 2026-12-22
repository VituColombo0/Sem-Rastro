"""Sem-Rastro: pipeline de remoção de traços de IA baseado em plugins."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("semrastro")
except PackageNotFoundError:  # executado sem instalar o pacote
    __version__ = "0.5.0"
