"""Contrato e descoberta de extensões locais."""

from __future__ import annotations

import importlib
import pkgutil
import re
from copy import deepcopy
from dataclasses import dataclass, field
from functools import lru_cache
from importlib.util import find_spec
from math import isfinite
from typing import ClassVar

from PIL import Image


@dataclass
class Resultado:
    imagem: Image.Image
    relatorio: dict = field(default_factory=dict)
    guia: Image.Image | None = None  # uso interno, nunca serializado no relatório


class Plugin:
    nome = "base"
    versao = "0.2.0"
    tipos = ("imagem",)
    parametros: ClassVar[dict] = {}
    limites: ClassVar[dict] = {}
    requer = ()

    def __init__(self, **params):
        if desconhecidos := params.keys() - self.parametros.keys():
            raise ValueError(f"Parâmetros desconhecidos de {self.nome}: {sorted(desconhecidos)}")
        self.params = deepcopy({**self.parametros, **params})
        for chave, valor in self.params.items():
            padrao = self.parametros[chave]
            tipo = type(padrao)
            if tipo is float and type(valor) in (float, int):
                if not isfinite(valor):
                    raise ValueError(f"{chave} precisa ser finito")
            elif padrao is None:
                # Opcional sem valor padrão (ex.: semente): aceita None ou inteiro.
                if valor is not None and type(valor) is not int:
                    raise ValueError(f"Tipo inválido para {chave}")
            elif type(valor) is not tipo:
                raise ValueError(f"Tipo inválido para {chave}")
            if chave in self.limites and valor is not None:
                minimo, maximo = self.limites[chave]
                if not minimo <= valor <= maximo:
                    raise ValueError(f"{chave} deve estar entre {minimo} e {maximo}")

    @classmethod
    def faltantes(cls):
        return [nome for nome in cls.requer if find_spec(nome) is None]

    def aplicar(self, img: Image.Image) -> Resultado:
        raise NotImplementedError


REGISTRO: dict[str, type[Plugin]] = {}


def registrar(cls):
    if (
        not isinstance(cls, type)
        or not issubclass(cls, Plugin)
        or cls.aplicar is Plugin.aplicar
        or not re.fullmatch(r"[a-z][a-z0-9_]*", cls.nome)
        or cls.nome in {"base", "garantido", "verificado"}
        or cls.tipos != ("imagem",)
        or not re.fullmatch(r"\d+\.\d+\.\d+", cls.versao)
        or not isinstance(cls.parametros, dict)
        or not isinstance(cls.requer, tuple)
        or not all(isinstance(x, str) and x.isidentifier() for x in cls.requer)
    ):
        raise ValueError("Contrato de plugin inválido")
    if cls.nome in REGISTRO:
        raise ValueError(f"Plugin duplicado: {cls.nome}")
    cls()  # valida os valores padrão sem carregar os modelos
    REGISTRO[cls.nome] = cls
    return cls


@lru_cache(maxsize=1)
def _descobrir():
    for m in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{m.name}")


def carregar_todos():
    _descobrir()
    return REGISTRO.copy()
