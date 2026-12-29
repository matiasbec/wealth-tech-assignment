from pathlib import Path
from threading import BoundedSemaphore
from unittest.mock import Mock, patch

import pytest

from wealth_api.infrastructure import embeddings
from wealth_api.infrastructure.embeddings import BgeEncoder


@pytest.fixture(autouse=True)
def clear_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "EMBEDDING_BATCH_SIZE",
        "EMBEDDING_MAX_CONCURRENCY",
        "ONNX_INTRA_OP_THREADS",
        "ONNX_INTER_OP_THREADS",
    ):
        monkeypatch.delenv(name, raising=False)


def make_encoder() -> BgeEncoder:
    with patch.object(embeddings, "Tokenizer") as tokenizer:
        tokenizer.from_file.return_value.num_special_tokens_to_add.return_value = 2
        return BgeEncoder(Path("model"), chunk_tokens=256, overlap=32)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("EMBEDDING_BATCH_SIZE", "0"),
        ("EMBEDDING_MAX_CONCURRENCY", "-1"),
        ("ONNX_INTRA_OP_THREADS", "1.5"),
        ("ONNX_INTER_OP_THREADS", "auto"),
    ],
)
def test_invalid_limit_fails_before_model_load(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(RuntimeError, match=name):
        make_encoder()


def test_default_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ONNX_INTRA_OP_THREADS", " ")
    monkeypatch.setenv("EMBEDDING_BATCH_SIZE", "")
    with (
        patch("onnxruntime.InferenceSession") as session,
        patch.object(embeddings, "BoundedSemaphore") as slots,
    ):
        encoder = make_encoder()
    assert encoder.batch_size == 16
    options = session.call_args.kwargs["sess_options"]
    assert options.intra_op_num_threads == options.inter_op_num_threads == 0
    slots.assert_not_called()


def test_independent_threads_and_ordered_batches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ONNX_INTRA_OP_THREADS", "1")
    monkeypatch.setenv("ONNX_INTER_OP_THREADS", "2")
    monkeypatch.setenv("EMBEDDING_BATCH_SIZE", "2")
    with patch("onnxruntime.InferenceSession") as session:
        encoder = make_encoder()
    options = session.call_args.kwargs["sess_options"]
    assert options.intra_op_num_threads == 1
    assert options.inter_op_num_threads == 2

    windows = [
        Mock(ids=[0, 1, 2], offsets=[(0, 0), (i, i + 1), (0, 0)]) for i in range(3)
    ]
    windows[0].overflowing = windows[1:]
    with (
        patch.object(encoder.tokenizer, "encode", return_value=windows[0]),
        patch.object(encoder, "_embed", side_effect=[[[1.0], [2.0]], [[3.0]]]) as embed,
    ):
        chunks = encoder.encode("abc")
    assert [len(call.args[0]) for call in embed.call_args_list] == [2, 1]
    assert [chunk.content for chunk in chunks] == ["a", "b", "c"]
    assert [chunk.embedding for chunk in chunks] == [[1.0], [2.0], [3.0]]


def test_search_and_upload_share_a_slot_and_release_it_on_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EMBEDDING_MAX_CONCURRENCY", "1")
    slots = BoundedSemaphore(1)
    with (
        patch("onnxruntime.InferenceSession"),
        patch.object(embeddings, "BoundedSemaphore", return_value=slots) as factory,
    ):
        encoder = make_encoder()
    factory.assert_called_once_with(1)

    def fail_tokenization(text: str) -> None:
        assert not slots.acquire(blocking=False)
        raise ValueError("tokenizer failed")

    with patch.object(encoder.tokenizer, "encode", side_effect=fail_tokenization):
        for encode in (encoder.encode, encoder.encode_query):
            with pytest.raises(ValueError, match="tokenizer failed"):
                encode("address proof")
            assert slots.acquire(blocking=False)
            slots.release()
