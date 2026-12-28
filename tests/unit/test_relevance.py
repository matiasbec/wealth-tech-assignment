import json

from scripts.seed import DATA, load_profiles


def test_relevance_labels_match_the_seed() -> None:
    titles = [doc.title for client in load_profiles() for doc in client.documents]
    assert len(titles) == len(set(titles)) == 90

    data = json.loads(DATA.with_name("relevance.json").read_text(encoding="utf-8"))
    assert set(data) == {"calibration", "validation"}
    queries: set[str] = set()
    for split, size, negatives in [("calibration", 20, 4), ("validation", 10, 2)]:
        cases = data[split]
        assert len(cases) == size
        assert sum(case.get("expect_empty", False) for case in cases) == negatives
        for case in cases:
            query = " ".join(case["query"].casefold().split())
            assert query and query not in queries, query
            queries.add(query)
            assert case["intent"].strip(), query
            labels = case["relevance"]
            assert not set(labels).difference(titles), query
            for grade in labels.values():
                assert type(grade) is int and grade in (0, 1, 2), query
            if "expected_any" in case:
                assert case["expected_any"], query
                assert all(labels[title] == 2 for title in case["expected_any"]), query
            if case.get("expect_empty", False):
                assert not any(labels.values()), query
            else:
                assert 2 in labels.values(), query
