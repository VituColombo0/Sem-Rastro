"""Registro de plugins. Cada plugin é uma classe com nome, versão, tipos aceitos e aplicar()."""
from __future__ import annotations
import importlib, pkgutil
from dataclasses import dataclass, field
from PIL import Image

@dataclass
class Resultado:
    imagem: Image.Image
    relatorio: dict = field(default_factory=dict)

class Plugin:
    nome = "base"
    versao = "0.0.0"
    tipos = ("imagem",)
    parametros: dict = {}

    def __init__(self, **params):
        self.params = {**self.parametros, **params}

    def aplicar(self, img: Image.Image) -> Resultado:
        raise NotImplementedError

REGISTRO: dict[str, type[Plugin]] = {}

def registrar(cls):
    REGISTRO[cls.nome] = cls
    return cls

def carregar_todos():
    for m in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{m.name}")
    return REGISTRO
