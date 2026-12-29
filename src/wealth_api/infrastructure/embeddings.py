from contextlib import nullcontext
from itertools import batched
from pathlib import Path
from threading import BoundedSemaphore

import numpy as np
import onnxruntime as ort  # type: ignore[import-untyped]
from tokenizers import Encoding, Tokenizer

from wealth_api.application.exceptions import InvalidSearchQuery
from wealth_api.application.ports import IndexedChunk
from wealth_api.config import optional_positive_int

DEFAULT_BATCH_SIZE = 16
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class BgeEncoder:
    """BGE-small-en-v1.5 using the tokenizer and weights bundled in the image."""

    def __init__(self, directory: Path, *, chunk_tokens: int, overlap: int) -> None:
        self.batch_size = (
            optional_positive_int("EMBEDDING_BATCH_SIZE") or DEFAULT_BATCH_SIZE
        )
        limit = optional_positive_int("EMBEDDING_MAX_CONCURRENCY")
        # Share one limit across uploads and searches, including tokenization.
        self._slots = BoundedSemaphore(limit) if limit else nullcontext()
        options = ort.SessionOptions()
        # Zero lets ONNX Runtime choose the thread count.
        options.intra_op_num_threads = (
            optional_positive_int("ONNX_INTRA_OP_THREADS") or 0
        )
        options.inter_op_num_threads = (
            optional_positive_int("ONNX_INTER_OP_THREADS") or 0
        )

        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        length = chunk_tokens + self.tokenizer.num_special_tokens_to_add(False)
        if length > 512 or not 0 <= overlap < chunk_tokens:
            raise ValueError("Invalid BGE chunk size or overlap")
        self.tokenizer.enable_truncation(length, stride=overlap)
        # Reserve room for the instruction without changing the user's token budget.
        self.query_tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.query_tokenizer.enable_truncation(512)
        self.session = ort.InferenceSession(
            str(directory / "model.onnx"),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )

    def encode_query(
        self, query: str, *, prefix: str = BGE_QUERY_PREFIX
    ) -> list[float]:
        with self._slots:
            window = self.tokenizer.encode(query)
            if window.overflowing or len(window.ids) <= 2:
                raise InvalidSearchQuery
            if prefix:
                window = self.query_tokenizer.encode(prefix + query)
                if window.overflowing:
                    raise InvalidSearchQuery
            return self._embed((window,))[0]

    def encode(self, content: str) -> list[IndexedChunk]:
        with self._slots:
            # Keep every overflow window. The offsets refer to the original text.
            first = self.tokenizer.encode(content)
            if len(first.ids) <= 2:
                return []
            chunks: list[IndexedChunk] = []
            for batch in batched([first, *first.overflowing], self.batch_size):
                # Exclude the surrounding [CLS] and [SEP] tokens before padding.
                passages = [content[w.offsets[1][0] : w.offsets[-2][1]] for w in batch]
                vectors = self._embed(batch)
                chunks.extend(
                    IndexedChunk(text, vector)
                    for text, vector in zip(passages, vectors, strict=True)
                )
            return chunks

    def _embed(self, batch: tuple[Encoding, ...]) -> list[list[float]]:
        width = max(len(w.ids) for w in batch)
        for window in batch:
            window.pad(width)
        inputs = {
            "input_ids": np.asarray([w.ids for w in batch], dtype=np.int64),
            "attention_mask": np.asarray(
                [w.attention_mask for w in batch], dtype=np.int64
            ),
            "token_type_ids": np.asarray([w.type_ids for w in batch], dtype=np.int64),
        }
        # BGE uses the first token ([CLS]) and L2 normalization.
        hidden = self.session.run(["last_hidden_state"], inputs)[0]
        vectors = np.asarray(hidden[:, 0, :], dtype=np.float32)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if not np.isfinite(norms).all() or (norms == 0).any():
            raise ValueError("Invalid embedding")
        return [vector.tolist() for vector in vectors / norms]
