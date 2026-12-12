"""Gera um banco DuckDB sintético com cenários "bons" e "quebrados".

Todos os dados são aleatórios (seed fixa) — nenhum dado real.
Relógio de referência: DEMO_NOW (as configs de exemplo usam o mesmo valor).
"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

DEMO_NOW = datetime(2026, 6, 30, 9, 0, 0)


def build_frames(seed: int = 42) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    today = pd.Timestamp(DEMO_NOW).normalize()

    # --- dimensão de clientes (chave única) --------------------------------
    n_cust = 500
    customers = pd.DataFrame({
        "customer_id": np.arange(1, n_cust + 1),
        "segment": rng.choice(["varejo", "atacado", "online"], n_cust),
        "city": rng.choice(["Cidade A", "Cidade B", "Cidade C", "Cidade D"], n_cust),
    })

    # --- QUEBRADO: snapshot de clientes com histórico (SCD2 sem filtro de vigência)
    changed = customers.sample(40, random_state=seed).assign(segment="online")
    customers_history = pd.concat([customers, changed], ignore_index=True)

    # --- fato de pedidos: 30 dias, carga contínua até "agora" --------------
    days = pd.date_range(today - pd.Timedelta(days=30), periods=31, freq="D")
    rows = []
    for d in days:
        n = int(rng.normal(1000, 40))
        if d == today:  # dia corrente parcial (até 09h)
            n = int(n * DEMO_NOW.hour / 24)
        secs = rng.integers(0, 86400 if d != today else DEMO_NOW.hour * 3600 - 1800, n)
        rows.append(pd.DataFrame({"order_ts": d + pd.to_timedelta(np.sort(secs), unit="s")}))
    orders = pd.concat(rows, ignore_index=True)
    orders.insert(0, "order_id", np.arange(1, len(orders) + 1))
    orders["customer_id"] = rng.integers(1, n_cust + 1, len(orders))
    orders["amount"] = rng.gamma(2.0, 60.0, len(orders)).round(2)
    orders["loaded_at"] = orders["order_ts"] + pd.Timedelta(minutes=15)

    # --- itens de pedido (1..4 por pedido) ----------------------------------
    n_items = rng.integers(1, 5, len(orders))
    order_items = pd.DataFrame({
        "order_id": np.repeat(orders["order_id"].to_numpy(), n_items),
        "sku": rng.integers(100, 160, int(n_items.sum())),
    })

    # --- QUEBRADO: tabela de pagamentos que parou de carregar há 5 dias -----
    stop = today - pd.Timedelta(days=5)
    payments = orders.loc[orders["order_ts"] < stop, ["order_id", "order_ts", "amount"]].copy()
    payments = payments.rename(columns={"order_ts": "paid_at"})
    payments["paid_at"] = payments["paid_at"] + pd.Timedelta(hours=1)

    # --- eventos web: volume estável (bom) e com queda ontem (quebrado) -----
    def events(drop_yesterday: bool) -> pd.DataFrame:
        parts = []
        for d in days[:-1]:
            n = int(rng.normal(5000, 150))
            if drop_yesterday and d == today - pd.Timedelta(days=1):
                n = int(n * 0.15)  # carga parcial: só 15% das linhas chegaram
            secs = rng.integers(0, 86400, n)
            parts.append(pd.DataFrame({"event_ts": d + pd.to_timedelta(secs, unit="s")}))
        df = pd.concat(parts, ignore_index=True)
        df["event_type"] = rng.choice(["view", "click", "add_to_cart"], len(df))
        return df

    return {
        "customers": customers,
        "customers_history": customers_history,
        "orders": orders,
        "order_items": order_items,
        "payments": payments,
        "web_events": events(drop_yesterday=False),
        "web_events_partial": events(drop_yesterday=True),
    }


def build_demo_db(path: str | Path, seed: int = 42) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    con = duckdb.connect(str(path))
    try:
        for name, df in build_frames(seed).items():
            con.register("__tmp", df)
            con.execute(f'CREATE TABLE "{name}" AS SELECT * FROM __tmp')
            con.unregister("__tmp")
    finally:
        con.close()
    return path
