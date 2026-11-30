import pytest

from marketworld.scenarios.randomness import SeededRandomStreams


def test_same_seed_and_namespace_reproduce_the_same_sequence() -> None:
    first = SeededRandomStreams(2026).stream("scenario.news")
    second = SeededRandomStreams(2026).stream("scenario.news")
    assert [first.random() for _ in range(5)] == [second.random() for _ in range(5)]


def test_consuming_one_namespace_does_not_shift_another() -> None:
    expected = SeededRandomStreams(77).stream("market.liquidity").random()

    streams = SeededRandomStreams(77)
    news = streams.stream("scenario.news")
    for _ in range(100):
        news.random()

    assert streams.stream("market.liquidity").random() == expected


def test_stream_returns_a_persistent_generator_and_lists_namespaces() -> None:
    streams = SeededRandomStreams(1)
    generator = streams.stream("market.events")
    assert streams.stream("market.events") is generator
    streams.stream("scenario.news")
    assert streams.namespaces == ("market.events", "scenario.news")


def test_invalid_seed_and_namespace_are_rejected() -> None:
    with pytest.raises(ValueError):
        SeededRandomStreams(-1)
    with pytest.raises(ValueError):
        SeededRandomStreams(1).stream(" scenario ")
