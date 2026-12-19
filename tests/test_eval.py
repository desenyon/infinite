def test_offline_holdout():
    from bench.evaluate import evaluate
    report = evaluate()
    assert report["holdout"]["passed"] == 20
    assert report["development"]["passed"] == 40
    assert all(row["calls"] == row["screens"] == row["pointer"] == 0 for row in report["cases"])
