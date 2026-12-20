import shutil
from pathlib import Path

from app.ingest import existing_doc_ids, ingest
from app.vectorstore import count_chunks
from tests.conftest import FIXTURES


def _setup_data(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    data.mkdir()
    shutil.copy(FIXTURES / "quy_trinh_nghi_phep.txt", data / "nghi_phep.txt")
    (data / "wfh.txt").write_text(
        "Remote work policy. Employees may work from home up to two days per week.", encoding="utf-8"
    )
    return data


def test_ingest_is_idempotent(tmp_path, settings, client, embeddings, sparse):
    data = _setup_data(tmp_path)

    r1 = ingest(data, settings, client, embeddings, sparse)
    n1 = count_chunks(client, settings.qdrant_collection)
    assert sorted(r1.added_files) == ["nghi_phep.txt", "wfh.txt"]
    assert n1 == r1.chunks_written > 0

    r2 = ingest(data, settings, client, embeddings, sparse)
    assert r2.added_files == [] and r2.updated_files == []
    assert sorted(r2.skipped_files) == ["nghi_phep.txt", "wfh.txt"]
    assert count_chunks(client, settings.qdrant_collection) == n1


def test_changed_file_replaces_old_chunks(tmp_path, settings, client, embeddings, sparse):
    data = _setup_data(tmp_path)
    ingest(data, settings, client, embeddings, sparse)
    old_ids = existing_doc_ids(client, settings.qdrant_collection)

    (data / "wfh.txt").write_text("Updated: remote work is allowed three days per week.", encoding="utf-8")
    r = ingest(data, settings, client, embeddings, sparse)

    assert r.updated_files == ["wfh.txt"]
    new_ids = existing_doc_ids(client, settings.qdrant_collection)
    assert new_ids["wfh.txt"] != old_ids["wfh.txt"]
    assert new_ids["nghi_phep.txt"] == old_ids["nghi_phep.txt"]

    points, _ = client.scroll(settings.qdrant_collection, limit=100, with_payload=True)
    wfh_texts = [p.payload["page_content"] for p in points if p.payload["metadata"]["source"] == "wfh.txt"]
    assert wfh_texts and all("Updated" in t for t in wfh_texts)


def test_prune_removes_deleted_files(tmp_path, settings, client, embeddings, sparse):
    data = _setup_data(tmp_path)
    ingest(data, settings, client, embeddings, sparse)
    (data / "wfh.txt").unlink()

    r = ingest(data, settings, client, embeddings, sparse, prune=True)
    assert r.removed_files == ["wfh.txt"]
    assert set(existing_doc_ids(client, settings.qdrant_collection)) == {"nghi_phep.txt"}


def test_recreate_resets_collection(tmp_path, settings, client, embeddings, sparse):
    data = _setup_data(tmp_path)
    ingest(data, settings, client, embeddings, sparse)
    n = count_chunks(client, settings.qdrant_collection)

    r = ingest(data, settings, client, embeddings, sparse, recreate=True)
    assert sorted(r.added_files) == ["nghi_phep.txt", "wfh.txt"]
    assert count_chunks(client, settings.qdrant_collection) == n
