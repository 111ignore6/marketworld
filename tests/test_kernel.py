from marketworld.simulation.kernel import SimulationKernel


def test_events_are_ordered_by_tick_then_insertion() -> None:
    kernel = SimulationKernel()
    seen: list[str] = []
    kernel.schedule(5, "late", lambda _: seen.append("late"))
    kernel.schedule(2, "first", lambda _: seen.append("first"))
    kernel.schedule(2, "second", lambda _: seen.append("second"))
    assert kernel.run() == 3
    assert seen == ["first", "second", "late"]


def test_run_until_leaves_future_event_pending() -> None:
    kernel = SimulationKernel()
    kernel.schedule(10, "future", lambda _: None)
    assert kernel.run(until=4) == 0
    assert kernel.now == 4
    assert kernel.pending_events == 1


def test_event_limit_does_not_advance_past_pending_due_events() -> None:
    kernel = SimulationKernel()
    kernel.schedule(2, "first", lambda _: None)
    kernel.schedule(3, "second", lambda _: None)

    assert kernel.run(until=10, max_events=1) == 1
    assert kernel.now == 2
    assert kernel.pending_events == 1

    assert kernel.run(until=10) == 1
    assert kernel.now == 10
    assert kernel.pending_events == 0
