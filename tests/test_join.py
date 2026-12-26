import duckdb
import pandas as pd
import pytest

from data_guardrails import Status, check_join

orders = pd.DataFrame({"order_id": [1, 2, 3, 4], "customer_id": [10, 10, 20, 30]})
customers = pd.DataFrame({"customer_id": [10, 20, 30], "name": ["a", "b", "c"]})


def test_many_to_one_ok():
    r = check_join(orders, customers, on="customer_id", expected="many_to_one")
    assert r.status == Status.PASS
    assert r.details["fan_out_ratio"] == 1.0
    assert r.details["rows_after_left_join"] == 4


def test_fan_out_detected_when_right_not_unique():
    dup = pd.concat([customers, customers.iloc[[0]]])  # customer 10 duplicado
    r = check_join(orders, dup, on="customer_id", expected="many_to_one")
    assert r.status == Status.FAIL
    assert r.details["right"]["duplicated_keys"] == 1
    assert r.details["rows_after_left_join"] == 6  # 2 pedidos do cliente 10 dobraram
    assert r.details["extra_rows"] == 2
    assert r.details["right"]["examples"] == [{"customer_id": 10, "rows": 2}]


def test_one_to_one_flags_left_duplicates():
    r = check_join(orders, customers, on="customer_id", expected="one_to_one")
    assert r.status == Status.FAIL
    assert "esquerdo" in r.message


def test_many_to_many_only_fails_on_fan_out_limit():
    r = check_join(orders, orders, on="customer_id", expected="many_to_many")
    assert r.status == Status.PASS
    r = check_join(orders, orders, on="customer_id", expected="many_to_many", max_fan_out=1.2)
    assert r.status == Status.FAIL


def test_unmatched_ratio_and_null_keys():
    left = pd.DataFrame({"k": [1, 2, None, 4]})
    right = pd.DataFrame({"k": [1, 2]})
    r = check_join(left, right, on="k", max_unmatched_ratio=0.25)
    assert r.details["unmatched_left_rows"] == 2  # None e 4
    assert r.details["left"]["null_keys"] == 1
    assert r.status == Status.FAIL


def test_composite_key_and_severity_warn():
    left = pd.DataFrame({"a": [1, 1], "b": [1, 2]})
    right = pd.DataFrame({"a": [1, 1, 1], "b": [1, 2, 2]})
    r = check_join(left, right, on=["a", "b"], severity="warn")
    assert r.status == Status.WARN
    assert r.details["rows_after_left_join"] == 3


def test_sql_tables_and_queries():
    con = duckdb.connect()
    con.register("o", orders)
    con.execute("create table c as select * from customers")
    assert check_join("o", "c", on="customer_id", con=con).passed
    q = "select customer_id from c union all select 10"
    assert check_join("o", q, on="customer_id", con=con).status == Status.FAIL


def test_query_with_trailing_semicolon():
    # SQL copiado de um editor costuma terminar em ";" (inclusive em bloco YAML `|`,
    # que deixa uma quebra de linha no fim); antes virava "(select ...;)" e ParserException
    con = duckdb.connect()
    con.register("o", orders)
    con.register("c", customers)
    left = "select order_id, customer_id from o;"
    right = "select customer_id from c ;\n"
    assert check_join(left, right, on="customer_id", con=con).passed
    dup = "select customer_id from c union all select 10;;"
    assert check_join(left, dup, on="customer_id", con=con).status == Status.FAIL


def test_invalid_expected():
    with pytest.raises(ValueError):
        check_join(orders, customers, on="customer_id", expected="one_to_few")
