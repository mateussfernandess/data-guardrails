"""Helpers para tratar DataFrames, tabelas e queries de forma uniforme via DuckDB."""
from __future__ import annotations

import itertools
from typing import Sequence, Union

import duckdb
import pandas as pd

Source = Union[pd.DataFrame, str]
_counter = itertools.count()


def qident(name: str) -> str:
    """Aspas em identificador SQL (coluna/tabela simples)."""
    return '"' + name.replace('"', '""') + '"'


def as_list(on: str | Sequence[str]) -> list[str]:
    return [on] if isinstance(on, str) else list(on)


def relation(con: duckdb.DuckDBPyConnection, src: Source) -> str:
    """Devolve um fragmento SQL utilizável em FROM.

    - DataFrame  -> registrado como view temporária
    - "select ..." / "with ..." -> subquery (o ";" final, comum em SQL copiado de
      um editor, é descartado: dentro dos parênteses ele vira erro de sintaxe)
    - outro texto -> nome de tabela/view (pode ter schema, ex.: raw.orders)
    """
    if isinstance(src, pd.DataFrame):
        view = f"__dg_df_{next(_counter)}"
        con.register(view, src)
        return view
    text = src.strip()
    if text.lower().startswith(("select", "with")):
        while text.endswith(";"):
            text = text[:-1].rstrip()
        return f"({text})"
    return ".".join(qident(p) for p in text.split("."))


def connect(con: duckdb.DuckDBPyConnection | None) -> duckdb.DuckDBPyConnection:
    return con if con is not None else duckdb.connect()
