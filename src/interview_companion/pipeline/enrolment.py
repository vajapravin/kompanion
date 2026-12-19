"""Optional 20-second voice enrolment helper for mixed-audio speaker matching (FR-16)."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from interview_companion.pipeline.diarize import _cosine_similarity


def save_enrolment_embedding(embedding: np.ndarray, output_path: Path) -> Path:
    """Persist a normalized float32 speaker embedding vector locally (never uploaded)."""
    vec = np.asarray(embedding, dtype=np.float32).ravel()
    norm = float(np.linalg.norm(vec))
    if norm > 0.0:
        vec = vec / norm
    output_path.parent.mkdir(parents=True, exist_ok=True)
    np.save(output_path, vec)
    return output_path


def load_enrolment_embedding(path: Path) -> np.ndarray:
    return np.load(path).astype(np.float32)


def match_candidate_cluster(
    enrolment_embedding: np.ndarray,
    cluster_centroids: dict[str, np.ndarray],
    *,
    min_similarity: float = 0.25,
) -> str | None:
    """Return the cluster ID (`SPEAKER_0` or `SPEAKER_1`) closest to the enrolled candidate voice."""
    if not cluster_centroids:
        return None
    best_id: str | None = None
    best_sim = -1.0
    for cid, centroid in cluster_centroids.items():
        sim = _cosine_similarity(enrolment_embedding, centroid)
        if sim > best_sim:
            best_sim = sim
            best_id = cid
    return best_id if best_sim >= min_similarity else None


def enrol_from_audio(
    audio_16k: np.ndarray,
    output_path: Path,
    *,
    model_source: str = "speechbrain/spkrec-ecapa-voxceleb",
) -> Path:
    """Compute and store a candidate voice embedding from a ~20s mono 16 kHz sample."""
    try:
        import torch  # type: ignore[import-not-found]
        from speechbrain.inference.speaker import EncoderClassifier  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Optional diarisation extra not installed. Install with: pip install -e '.[diarize]'"
        ) from exc

    classifier = EncoderClassifier.from_hparams(source=model_source, run_opts={"device": "cpu"})
    tensor = torch.from_numpy(audio_16k.astype(np.float32)).unsqueeze(0)
    emb = classifier.encode_batch(tensor).squeeze().detach().cpu().numpy()
    return save_enrolment_embedding(emb, output_path)
