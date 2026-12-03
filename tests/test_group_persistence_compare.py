from marketworld.benchmarks import group_persistence_compare


def test_sql_trace_parses_each_repeated_timeline_shape_once(monkeypatch) -> None:
    calls = 0
    parse_rows = group_persistence_compare._values_row_count

    def counted(statement: str) -> int:
        nonlocal calls
        calls += 1
        return parse_rows(statement)

    monkeypatch.setattr(group_persistence_compare, "_values_row_count", counted)
    shapes: dict[str, int] = {}
    statement = "INSERT INTO timeline (sequence) VALUES (1),(2),(3)"

    assert group_persistence_compare._remember_timeline_shape(shapes, statement) is True
    assert group_persistence_compare._remember_timeline_shape(shapes, statement) is False
    assert shapes == {statement: 3}
    assert calls == 1
