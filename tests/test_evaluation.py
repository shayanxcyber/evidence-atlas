import json
import subprocess
import sys

import pytest

from atlas.store import Store


def test_cli_evaluates_imported_documents_and_exports_the_receipt(tmp_path):
    store = Store(tmp_path / "atlas.sqlite")
    source = store.ingest("Dispatch.md", "Retry delivery after 30 seconds.")
    store.ingest("Queue.md", "Queue capacity is 32 items.")
    suite = tmp_path / "suite.json"
    suite.write_text(
        json.dumps(
            [
                {
                    "id": "retry",
                    "question": "When does delivery retry?",
                    "expected_sources": ["dispatch.md", "queue.md"],
                },
                {"id": "miss", "question": "telescope", "expected_sources": ["dispatch.md"]},
            ]
        ),
        encoding="utf-8",
    )
    output = tmp_path / "receipt.json"
    command = [
        sys.executable,
        "-m",
        "atlas",
        "evaluate",
        "--database",
        str(store.path),
        "--suite",
        str(suite),
        "--k",
        "1",
        "--output",
        str(output),
    ]
    run = subprocess.run(command, capture_output=True, text=True, check=True)
    receipt = json.loads(output.read_text(encoding="utf-8"))
    summary = json.loads(run.stdout)

    assert summary["suite_sha256"] == receipt["suite_sha256"]
    assert summary["recall"] == 0.25
    assert summary["mrr"] == 0.5
    assert receipt["cases"][0]["relevant_ranks"] == [1]
    assert receipt["cases"][0]["expected_document_ids"][0] == source["document_id"]
    assert receipt["cases"][0]["hits"][0]["version_id"] == source["version_id"]
    assert receipt["cases"][1]["relevant_ranks"] == []
    assert store.runs("evaluation") == [receipt]
    assert len(store.documents()) == 2


def test_custom_suite_uses_one_snapshot_during_a_concurrent_import(tmp_path, monkeypatch):
    store = Store(tmp_path / "atlas.sqlite")
    source = store.ingest("dispatch.md", "Retry delivery after 30 seconds.")
    before = store.fingerprint()
    cases = [
        {"id": case_id, "question": "retry", "expected_sources": ["dispatch.md"]}
        for case_id in ("first", "second")
    ]
    suite = tmp_path / "suite.json"
    suite.write_text(json.dumps(cases), encoding="utf-8")
    search = store._search

    def search_while_importing(db, question, limit):
        hits = search(db, question, limit)
        store.ingest("dispatch.md", "Delivery has been discontinued.")
        return hits

    with monkeypatch.context() as patch:
        patch.setattr(store, "_search", search_while_importing)
        result = store.evaluate(suite_path=suite)

    assert result["corpus_fingerprint"] == before
    assert result["recall"] == 1
    assert [case["hits"][0]["version_id"] for case in result["cases"]] == [source["version_id"]] * 2
    assert store.fingerprint() != before

    suite.write_text(json.dumps(cases, sort_keys=True, indent=2), encoding="utf-8")
    after = store.evaluate(suite_path=suite)
    assert after["suite_sha256"] == result["suite_sha256"]
    assert after["recall"] == 0
    assert store.runs("evaluation") == [after, result]
    assert store.document(source["document_id"], source["version_id"])["content"] == (
        "Retry delivery after 30 seconds."
    )


@pytest.mark.parametrize(
    "suite_text,error",
    [
        ("{", "Invalid JSON suite"),
        ("[]", "nonempty JSON array"),
        ('[{"id":"a","question":"retry","expected_sources":[]}]', "nonempty list"),
        ('[{"id":"a","question":"retry","expected_sources":["notes.md","NOTES.md"]}]', "repeats"),
        (
            '[{"id":"a","question":"retry","expected_sources":["notes.md"]},'
            '{"id":"a","question":"retry","expected_sources":["notes.md"]}]',
            "Duplicate case id",
        ),
        ('[{"id":"a","question":"retry","expected_sources":["missing.md"]}]', "missing.md"),
    ],
)
def test_invalid_suites_do_not_save_partial_runs(tmp_path, suite_text, error):
    store = Store(tmp_path / "atlas.sqlite")
    store.ingest("notes.md", "Retry if the request is throttled.")
    suite = tmp_path / "suite.json"
    suite.write_text(suite_text, encoding="utf-8")

    with pytest.raises(ValueError, match=error):
        store.evaluate(suite_path=suite)
    assert store.runs("evaluation") == []


def test_custom_run_does_not_seed_a_workspace(tmp_path):
    store = Store(tmp_path / "atlas.sqlite")
    suite = tmp_path / "suite.json"
    suite.write_text(
        '[{"id":"retry","question":"retry","expected_sources":["retry-policy.md"]}]', encoding="utf-8"
    )
    run = subprocess.run(
        [sys.executable, "-m", "atlas", "evaluate", "--database", str(store.path), "--suite", str(suite)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert run.returncode == 2
    assert "retry-policy.md" in run.stderr
    assert "Traceback" not in run.stderr
    assert store.documents() == []
    assert store.runs("evaluation") == []
