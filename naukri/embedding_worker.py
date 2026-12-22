"""Local CPU-only MiniLM inference. Run as a separate process, never in Chrome's worker."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import sys

from .matcher_files import ONNX, PROJECT, REVISION, verified
from .matching import _ALIASES, _DEFAULT_SKILLS, _clean
from .storage import LocalStore


def terms(preferences):
    # Use the same phrase boundaries and aliases as the existing ranking rules.
    patterns = {}
    for skill in preferences.get("preferred_skills", _DEFAULT_SKILLS):
        name = _clean(skill).replace("-", " ")
        if name:
            pattern = _ALIASES.get(name, r"(?<!\w)" + re.escape(name) + r"(?!\w)")
            patterns.setdefault(pattern, skill)
    return [(name, re.compile(pattern)) for pattern, name in patterns.items()]


def mentions(text, vocabulary):
    text = _clean(text)
    return [name for name, pattern in vocabulary if pattern.search(text)]


def clean_text(text):
    return " ".join(re.sub(r"(?:https?://|www\.)\S+|\S+@\S+|\+?\d[\d -]{8,}\d", " ", text).split())


class Encoder:
    """Pool token embeddings per window, then combine windows without dropping long JDs."""

    def __init__(self, folder):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        ort.disable_telemetry_events()
        self.np = np
        self.codec = Tokenizer.from_str(verified(folder, "tokenizer.json").decode("utf-8"))
        self.codec.no_padding()
        self.codec.enable_truncation(max_length=256, stride=24)
        options = ort.SessionOptions()
        options.intra_op_num_threads = min(4, os.cpu_count() or 1)
        options.inter_op_num_threads = 1
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.session = ort.InferenceSession(verified(folder, ONNX), sess_options=options,
                                            providers=["CPUExecutionProvider"])
        self.inputs = {item.name for item in self.session.get_inputs()}

    def unit(self, matrix):
        np = self.np
        norm = np.linalg.norm(matrix, axis=1, keepdims=True)
        if not np.isfinite(norm).all() or (norm < 1e-8).any():
            raise ValueError("Invalid vector")
        return matrix / norm

    def encode(self, texts):
        np = self.np
        chunks = []
        for index, text in enumerate(texts):
            first = self.codec.encode(text)
            for n, part in enumerate([first, *first.overflowing]):
                ids = part.ids
                weight = max(1, len(ids) - 2 - (24 if n else 0))
                chunks.append((index, ids, weight))
        chunks.sort(key=lambda c: len(c[1]))
        pooled = np.zeros((len(texts), 384), dtype=np.float32)
        for offset in range(0, len(chunks), 12):
            group = chunks[offset:offset+12]
            ids = np.zeros((len(group), len(group[-1][1])), dtype=np.int64)
            mask = np.zeros_like(ids)
            for n, (_, seq, _) in enumerate(group):
                ids[n, :len(seq)] = seq
                mask[n, :len(seq)] = 1
            feed = dict(input_ids=ids, attention_mask=mask)
            if "token_type_ids" in self.inputs:
                feed["token_type_ids"] = np.zeros_like(ids)
            tokens = self.session.run(None, feed)[0]
            # Padding contributes neither content nor weight. L2 normalization
            # after summing is identical to L2 normalization after mean pooling.
            vectors = self.unit((tokens * mask[:, :, None].astype(np.float32)).sum(axis=1))
            for (index, _, weight), vector in zip(group, vectors):
                pooled[index] += vector * weight
        return self.unit(pooled)


def resume_vector(encoder, store, pdf, vocabulary):
    """Cache only the vector and skill labels. The PDF text never goes into a report."""
    key = hashlib.sha256(pdf + REVISION.encode() + b"window-v1" + repr(vocabulary).encode()).hexdigest()
    try:
        saved = json.loads(store.get("resume-vector.json")[0])
        if saved["key"] == key:
            vector = encoder.np.asarray(saved["vector"], dtype="float32")
            if vector.shape == (384,) and isinstance(saved["skills"], list):
                return encoder.unit(vector[None, :])[0], set(saved["skills"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(pdf))
    text = clean_text("\n".join(page.extract_text() or "" for page in reader.pages))
    if len(text) < 80:
        raise ValueError("Insufficient readable resume text")
    vector = encoder.encode([text[:100000]])[0]
    skills = mentions(text, vocabulary)
    try:
        store.put("resume-vector.json", json.dumps(dict(
            key=key, vector=vector.tolist(), skills=skills), allow_nan=False).encode())
    except OSError:
        pass
    return vector, set(skills)


def compare(request):
    store = LocalStore(PROJECT / "private" / "matcher")
    encoder = Encoder(store.root)
    vocabulary = terms(request["preferences"])
    pdf = base64.b64decode(request["pdf"], validate=True)
    resume, present = resume_vector(encoder, store, pdf, vocabulary)
    results = []
    texts = request["texts"]
    for start in range(0, len(texts), 48):
        batch = [clean_text(text) for text in texts[start:start+48]]
        similarities = encoder.encode(batch) @ resume
        for text, similarity in zip(batch, similarities):
            names = mentions(text, vocabulary)
            results.append(dict(semantic=round(100 * min(1., max(0., float(similarity))), 1),
                                matched=[name for name in names if name in present],
                                gaps=[name for name in names if name not in present]))
    return results


def main():
    os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", TOKENIZERS_PARALLELISM="false")
    if sys.argv[1:] == ["--check"]:
        encoder = Encoder(PROJECT / "private" / "matcher")
        v = encoder.encode(["Java backend", "Java backend"])
        if v.shape != (2, 384) or float(v[0] @ v[1]) < 0.999:
            raise ValueError("Local model check failed")
        print("MiniLM offline CPU check passed.")
        return
    data = compare(json.load(sys.stdin.buffer))
    sys.stdout.buffer.write(json.dumps(data, allow_nan=False).encode("utf-8"))


if __name__ == "__main__":
    main()
