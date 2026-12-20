import shutil
import stat
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from langchain_core.documents import Document
from langchain_qdrant import QdrantVectorStore

from app.ingest import existing_doc_ids, ingest
from app.loaders import file_hash
from app.vectorstore import count_chunks, ensure_collection, make_vectorstore
from tests.conftest import FIXTURES


def _setup_data(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    data.mkdir()
    shutil.copy(FIXTURES / "quy_trinh_nghi_phep.txt", data / "nghi_phep.txt")
    (data / "wfh.txt").write_text(
        "Remote work policy. Employees may work from home up to two days per week.", encoding="utf-8"
    )
    return data


def test_cli_returns_nonzero_on_partial_failure(tmp_path, monkeypatch, settings):
    from app import ingest as cli

    monkeypatch.setattr("sys.argv", ["ingest", "--path", str(tmp_path)])
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    for name in ("setup_logging", "make_client", "make_embeddings", "make_sparse_embeddings"):
        monkeypatch.setattr(cli, name, Mock())
    monkeypatch.setattr(cli, "count_chunks", Mock(return_value=2))
    report = cli.IngestReport(added_files=["ok.txt"], failed_files=["bad.txt"])
    monkeypatch.setattr(cli, "ingest", Mock(return_value=report))
    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 1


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


def _points(client, settings):
    points, _ = client.scroll(settings.qdrant_collection, limit=100, with_payload=True)
    return {p.id: p.payload for p in points}


def test_pdf_continuation_and_unreadable_replacement(
    tmp_path, settings, client, embeddings, sparse, make_pdf
):
    args = settings, client, embeddings, sparse
    path = make_pdf(tmp_path / "fees.pdf", [
        "Fees\nEffective date: 2026-11-30\n1. Transfers\nDomestic fee: 5.",
        "",
        "International fee: 20.",
    ])
    assert ingest(tmp_path, *args).added_files == ["fees.pdf"]
    before = _points(client, settings)
    transfers = {
        p["metadata"]["page"]: p["page_content"]
        for p in before.values() if p["metadata"].get("section") == "1. Transfers"
    }
    assert transfers == {
        1: "Fees › 1. Transfers\n\nDomestic fee: 5.",
        3: "Fees › 1. Transfers\n\nInternational fee: 20.",
    }
    assert all(p["metadata"]["effective_date"] == "2026-11-30" for p in before.values())

    path.write_bytes(b"corrupt pdf")
    report = ingest(tmp_path, *args, prune=True)
    assert report.failed_files == ["fees.pdf"] and not report.updated_files
    assert _points(client, settings) == before


def test_identical_files_have_independent_points(tmp_path, settings, client, embeddings, sparse):
    args = settings, client, embeddings, sparse
    for name in ["a.txt", "b.txt"]:
        (tmp_path / name).write_text("Shared policy.", encoding="utf-8")
    assert ingest(tmp_path, *args).added_files == ["a.txt", "b.txt"]
    before = _points(client, settings)
    assert sorted(p["metadata"]["source"] for p in before.values()) == ["a.txt", "b.txt"]
    assert ingest(tmp_path, *args).skipped_files == ["a.txt", "b.txt"]

    (tmp_path / "a.txt").write_text("Revised policy.", encoding="utf-8")
    assert ingest(tmp_path, *args).updated_files == ["a.txt"]
    (tmp_path / "a.txt").unlink()
    assert ingest(tmp_path, *args, prune=True).removed_files == ["a.txt"]
    assert _points(client, settings) == {
        k: v for k, v in before.items() if v["metadata"]["source"] == "b.txt"
    }


def test_same_relative_name_across_roots(tmp_path, settings, client, embeddings, sparse):
    args = settings, client, embeddings, sparse
    left, right = tmp_path / "left", tmp_path / "right"
    for root in [left, right]:
        root.mkdir()
        (root / "same.txt").write_text("Same text.", encoding="utf-8")
        assert ingest(root, *args, prune=True).added_files == ["same.txt"]
    assert len(_points(client, settings)) == 2
    assert len(existing_doc_ids(client, settings.qdrant_collection)) == 2
    (right / "same.txt").write_text("Different text.", encoding="utf-8")
    assert ingest(right, *args).updated_files == ["same.txt"]
    assert ingest(left, *args).skipped_files == ["same.txt"]
    assert sorted(p["page_content"] for p in _points(client, settings).values()) == [
        "Different text.", "Same text.",
    ]
    (left / "same.txt").unlink()
    assert ingest(left, *args, prune=True).removed_files == ["same.txt"]
    assert [p["page_content"] for p in _points(client, settings).values()] == ["Different text."]


def test_prune_file_and_subtree_stays_in_scope(tmp_path, settings, client, embeddings, sparse):
    args = settings, client, embeddings, sparse
    sub = tmp_path / "sub"
    sub.mkdir()
    for name in ["keep.txt", "sub/keep.txt", "sub/gone.txt"]:
        (tmp_path / name).write_text(f"Contents of {name}.", encoding="utf-8")
    ingest(tmp_path, *args)
    before = _points(client, settings)
    (sub / "gone.txt").unlink()
    assert not ingest(tmp_path, *args).removed_files
    assert _points(client, settings) == before
    report = ingest(sub / "keep.txt", *args, prune=True)
    assert not report.removed_files and not report.chunks_written
    assert _points(client, settings) == before

    (sub / "keep.txt").write_text("Updated.", encoding="utf-8")
    report = ingest(sub, *args, prune=True)
    assert report.updated_files == ["sub/keep.txt"]
    assert report.removed_files == ["sub/gone.txt"]
    assert sorted(ingest(tmp_path, *args).skipped_files) == ["keep.txt", "sub/keep.txt"]
    assert sorted(p["page_content"] for p in _points(client, settings).values()) == [
        "Contents of keep.txt.", "Updated.",
    ]


@pytest.mark.parametrize("existing", [False, True], ids=["add", "update"])
@pytest.mark.parametrize("failure", ["before-write", "partial-write", "short-return"])
def test_failed_write_preserves_old_points_and_retries(
    tmp_path, settings, client, embeddings, sparse, monkeypatch, existing, failure
):
    args = settings, client, embeddings, sparse
    data = _setup_data(tmp_path)
    ingest(data, *args)
    before = _points(client, settings)
    name = "wfh.txt" if existing else "new.txt"
    (data / name).write_text("Revised.\n" * 50, encoding="utf-8")
    add = QdrantVectorStore.add_documents
    staged = []

    def fail(store, documents, *, ids, **kwargs):
        if failure != "before-write":
            staged.extend(add(store, documents[:1], ids=ids[:1], **kwargs))
            if failure == "short-return":
                return staged
        raise RuntimeError("simulated write failure")

    with monkeypatch.context() as patch:
        patch.setattr(QdrantVectorStore, "add_documents", fail)
        report = ingest(data, *args, prune=True)
    assert len(staged) == (0 if failure == "before-write" else 1)
    assert report.failed_files == [name]
    assert not report.updated_files and not report.added_files and not report.removed_files
    assert report.chunks_written == report.embedding_tokens == 0
    assert _points(client, settings) == before

    retry = ingest(data, *args)
    assert (retry.updated_files if existing else retry.added_files) == [name]
    points = _points(client, settings)
    written = [p for p in points.values() if p["metadata"]["source"] == name]
    assert len(written) == retry.chunks_written > 1
    assert all("Revised." in p["page_content"] for p in written)
    assert name in ingest(data, *args).skipped_files
    assert _points(client, settings) == points


def test_empty_update_and_missing_root_cannot_prune(tmp_path, settings, client, embeddings, sparse):
    args = settings, client, embeddings, sparse
    data = _setup_data(tmp_path)
    ingest(data, *args)
    before = _points(client, settings)
    (data / "wfh.txt").write_text(" \n\t", encoding="utf-8")
    (data / "nghi_phep.txt").unlink()
    report = ingest(data, *args, prune=True)
    assert report.failed_files == ["wfh.txt"] and not report.removed_files
    with pytest.raises(FileNotFoundError):
        ingest(data / "missing", *args, prune=True)
    assert _points(client, settings) == before


def test_corrupt_utf8_update_keeps_previous_points(tmp_path, settings, client, embeddings, sparse):
    args = settings, client, embeddings, sparse
    path = tmp_path / "policy.txt"
    path.write_text("Original.", encoding="utf-8")
    ingest(tmp_path, *args)
    before = _points(client, settings)
    assert before
    path.write_bytes(b"Partial update \xff\xfe")
    report = ingest(tmp_path, *args, prune=True)
    assert report.failed_files == ["policy.txt"] and not report.updated_files
    assert report.chunks_written == 0
    assert _points(client, settings) == before


def test_file_replaced_after_hashing_is_not_published(
    tmp_path, settings, client, embeddings, sparse, monkeypatch
):
    args = settings, client, embeddings, sparse
    path = tmp_path / "policy.txt"
    path.write_text("Original.", encoding="utf-8")
    ingest(tmp_path, *args)
    before = _points(client, settings)
    assert before
    path.write_text("Version A.", encoding="utf-8")

    def replace_after_hash(file):
        digest = file_hash(file)
        file.write_text("Version B.", encoding="utf-8")
        return digest

    with monkeypatch.context() as patch:
        patch.setattr("app.ingest.file_hash", replace_after_hash)
        report = ingest(tmp_path, *args, prune=True)
    assert report.failed_files == ["policy.txt"] and not report.updated_files
    assert _points(client, settings) == before
    assert ingest(tmp_path, *args).updated_files == ["policy.txt"]
    [point] = _points(client, settings).values()
    assert point["page_content"] == "Version B."
    assert point["metadata"]["doc_id"] == file_hash(path)


def _simulate_directory_link(patch, link, target, kind):
    """Leave descendant lstat results ordinary, as with a real ancestor link."""
    lstat, resolve = Path.lstat, Path.resolve

    def link_stat(path):
        if path != link:
            return lstat(path)
        if kind == "symlink":
            return SimpleNamespace(st_mode=stat.S_IFLNK)
        return SimpleNamespace(
            st_mode=stat.S_IFDIR,
            st_file_attributes=stat.FILE_ATTRIBUTE_DIRECTORY | stat.FILE_ATTRIBUTE_REPARSE_POINT,
            st_reparse_tag=0xA0000003 if kind == "junction" else 0x80000001,
        )

    def resolve_link(path, strict=False):
        if path.is_relative_to(link):
            return target / path.relative_to(link)
        return resolve(path, strict=strict)

    patch.setattr(Path, "lstat", link_stat)
    patch.setattr(Path, "resolve", resolve_link)


@pytest.mark.parametrize("kind", ["symlink", "junction", "other-reparse-point"])
@pytest.mark.parametrize("invocation", ["directory", "file"])
def test_linked_ancestor_rejected_before_collection_access(
    tmp_path, settings, client, embeddings, sparse, monkeypatch, kind, invocation
):
    args = settings, client, embeddings, sparse
    docs = tmp_path / "docs"
    link = docs / "old"
    sub = link / "sub"
    sub.mkdir(parents=True)
    file = sub / "file.txt"
    file.write_text("Original.", encoding="utf-8")
    ingest(docs, *args)
    before = _points(client, settings)
    assert len(before) == 1

    # Model the target's visible contents without privileged filesystem links.
    target = tmp_path / "target"
    (target / "sub").mkdir(parents=True)
    if invocation == "directory":
        file.unlink()
        requested = sub
    else:
        file.write_text("Unrelated replacement.", encoding="utf-8")
        requested = file

    setup = Mock(wraps=ensure_collection)
    with monkeypatch.context() as patch:
        _simulate_directory_link(patch, link, target, kind)
        patch.setattr("app.ingest.ensure_collection", setup)
        with pytest.raises(ValueError, match="reparse point"):
            ingest(requested, *args, prune=True)
    setup.assert_not_called()
    assert _points(client, settings) == before


@pytest.mark.parametrize("kind", ["symlink", "junction", "other-reparse-point"])
def test_prune_protects_original_path_of_excluded_directory(
    tmp_path, settings, client, embeddings, sparse, monkeypatch, kind
):
    args = settings, client, embeddings, sparse
    root = tmp_path / "data"
    link = root / "team"
    target = tmp_path / "different-target"
    (link / "sub").mkdir(parents=True)
    target.mkdir()
    old = link / "sub" / "keep.txt"
    gone = root / "gone.txt"
    old.write_text("Keep this version.", encoding="utf-8")
    gone.write_text("Remove this version.", encoding="utf-8")
    ingest(root, *args)
    before = _points(client, settings)
    protected = {k: p for k, p in before.items() if p["metadata"]["source"] == "team/sub/keep.txt"}
    assert len(protected) == 1 and len(before) == 2
    old.unlink()
    gone.unlink()
    iterdir = Path.iterdir

    def no_descent(path):
        assert path not in (link, target), "must not scan a replacement link"
        return iterdir(path)

    with monkeypatch.context() as patch:
        _simulate_directory_link(patch, link, target, kind)
        patch.setattr(Path, "iterdir", no_descent)
        with pytest.raises(ValueError, match="reparse point"):
            ingest(link, *args, prune=True)
        report = ingest(root, *args, prune=True)
    assert report.removed_files == ["gone.txt"]
    assert _points(client, settings) == protected


def test_incomplete_scan_aborts_before_prune(tmp_path, settings, client, embeddings, sparse, monkeypatch):
    args = settings, client, embeddings, sparse
    sub = _setup_data(tmp_path)
    ingest(tmp_path, *args)
    before = _points(client, settings)
    iterdir = Path.iterdir

    def unreadable(path):
        if path == sub:
            raise PermissionError(path)
        return iterdir(path)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "iterdir", unreadable)
        with pytest.raises(PermissionError):
            ingest(tmp_path, *args, prune=True)
    assert _points(client, settings) == before


def test_retry_repairs_missing_chunks_and_interrupted_cleanup(
    tmp_path, settings, client, embeddings, sparse, monkeypatch
):
    args = settings, client, embeddings, sparse
    path = tmp_path / "policy.txt"
    path.write_text("Old policy.\n" * 50, encoding="utf-8")
    ingest(tmp_path, *args)
    original = _points(client, settings)
    assert len(original) > 1
    client.delete(settings.qdrant_collection, points_selector=[next(iter(original))])
    assert ingest(tmp_path, *args).updated_files == ["policy.txt"]
    assert _points(client, settings) == original

    def interrupt(*args, **kwargs):
        raise RuntimeError("cleanup unavailable")

    path.write_text("New policy.", encoding="utf-8")
    with monkeypatch.context() as patch:
        patch.setattr(client, "delete", interrupt)
        report = ingest(tmp_path, *args)
    assert report.failed_files == ["policy.txt"] and not report.updated_files
    interrupted = _points(client, settings)
    assert all(interrupted[k] == v for k, v in original.items())
    assert ingest(tmp_path, *args).updated_files == ["policy.txt"]
    assert [p["page_content"] for p in _points(client, settings).values()] == ["New policy."]
    assert ingest(tmp_path, *args).skipped_files == ["policy.txt"]


@pytest.mark.parametrize("legacy_source", ["old.txt", "sub/old.txt"])
def test_legacy_points_are_not_claimed_or_pruned(
    tmp_path, settings, client, embeddings, sparse, legacy_source
):
    args = settings, client, embeddings, sparse
    path = tmp_path / "sub" / "old.txt"
    path.parent.mkdir()
    path.write_text("Original.", encoding="utf-8")
    ensure_collection(client, settings, embeddings)
    store = make_vectorstore(client, settings, embeddings, sparse)
    metadata = {"source": legacy_source, "doc_id": file_hash(path), "chunk_index": 0}
    store.add_documents([Document(page_content="Original.", metadata=metadata)])
    before = _points(client, settings)
    report = ingest(path, *args, prune=True)
    assert report.failed_files == ["old.txt"] and not report.skipped_files
    assert not report.added_files and not report.updated_files and not report.chunks_written
    assert _points(client, settings) == before
    path.write_text("Possibly another root.", encoding="utf-8")
    assert ingest(tmp_path, *args).failed_files == ["sub/old.txt"]
    path.unlink()
    assert not ingest(tmp_path, *args, prune=True).removed_files
    assert _points(client, settings) == before
