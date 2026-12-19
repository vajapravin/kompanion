"""Mixed-audio two-speaker diarisation fallback using SpeechBrain (Apache-2.0, FR-15).

SpeechBrain avoids gated Hugging Face model terms required by pyannote.audio. When optional
dependencies (`speechbrain`, `torch`) are not installed, a clean error explains how to install
the `diarize` extra; core clustering and speaker-mapping helpers stay lightweight and testable.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
import soundfile as sf

from interview_companion.models import SpeakerRole, Word


@dataclass
class SpeakerCluster:
    cluster_id: str  # "SPEAKER_0" or "SPEAKER_1"
    start_s: float
    end_s: float
    sample_text: str


def _cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def cluster_two_speakers(embeddings: np.ndarray) -> list[int]:
    """Simple deterministic 2-cluster k-means using cosine distance on speaker embeddings."""
    n = embeddings.shape[0]
    if n == 0:
        return []
    if n == 1:
        return [0]

    # Pick the two farthest embeddings as initial centroids
    best_pair = (0, 1)
    min_sim = 2.0
    for i in range(n):
        for j in range(i + 1, n):
            sim = _cosine_similarity(embeddings[i], embeddings[j])
            if sim < min_sim:
                min_sim = sim
                best_pair = (i, j)

    c0 = embeddings[best_pair[0]].astype(np.float32).copy()
    c1 = embeddings[best_pair[1]].astype(np.float32).copy()
    labels = [0] * n

    for _ in range(12):
        new_labels = [
            0
            if _cosine_similarity(embeddings[i], c0) >= _cosine_similarity(embeddings[i], c1)
            else 1
            for i in range(n)
        ]
        if new_labels == labels:
            break
        labels = new_labels
        idx0 = [i for i, lbl in enumerate(labels) if lbl == 0]
        idx1 = [i for i, lbl in enumerate(labels) if lbl == 1]
        if idx0:
            c0 = embeddings[idx0].mean(axis=0)
        if idx1:
            c1 = embeddings[idx1].mean(axis=0)

    return labels


def group_word_segments(words: list[Word], *, pause_split_s: float = 1.2) -> list[list[Word]]:
    """Split transcript words into short acoustic segments separated by pauses."""
    if not words:
        return []
    ordered = sorted(words, key=lambda w: (w.start, w.end))
    groups: list[list[Word]] = [[ordered[0]]]
    for w in ordered[1:]:
        if w.start - groups[-1][-1].end <= pause_split_s:
            groups[-1].append(w)
        else:
            groups.append([w])
    return groups


def diarize_words_with_speechbrain(
    audio_16k: np.ndarray,
    words: list[Word],
    *,
    sample_rate: int = 16_000,
    model_source: str = "speechbrain/spkrec-ecapa-voxceleb",
) -> tuple[list[Word], list[SpeakerCluster]]:
    """Assign SPEAKER_0 / SPEAKER_1 cluster hints using SpeechBrain ECAPA embeddings."""
    try:
        import torch  # type: ignore[import-not-found]
        from speechbrain.inference.speaker import EncoderClassifier  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Optional diarisation extra not installed. Install with: pip install -e '.[diarize]'"
        ) from exc

    groups = group_word_segments(words)
    if not groups:
        return words, []

    classifier = EncoderClassifier.from_hparams(source=model_source, run_opts={"device": "cpu"})
    embeddings = []
    for grp in groups:
        i0 = max(0, int(grp[0].start * sample_rate))
        i1 = min(len(audio_16k), max(i0 + sample_rate // 4, int(grp[-1].end * sample_rate)))
        chunk = audio_16k[i0:i1]
        if chunk.size < sample_rate // 4:
            chunk = np.pad(chunk, (0, sample_rate // 4 - chunk.size))
        tensor = torch.from_numpy(chunk.astype(np.float32)).unsqueeze(0)
        emb = classifier.encode_batch(tensor).squeeze().detach().cpu().numpy()
        embeddings.append(emb)

    labels = cluster_two_speakers(np.stack(embeddings, axis=0))
    return apply_cluster_labels(groups, labels)


def apply_cluster_labels(
    groups: list[list[Word]],
    labels: list[int],
) -> tuple[list[Word], list[SpeakerCluster]]:
    """Attach temporary cluster metadata and collect the first utterance of each speaker."""
    tagged: list[Word] = []
    previews: dict[str, SpeakerCluster] = {}
    for grp, lbl in zip(groups, labels, strict=True):
        cid = f"SPEAKER_{lbl}"
        if cid not in previews:
            previews[cid] = SpeakerCluster(
                cluster_id=cid,
                start_s=grp[0].start,
                end_s=grp[-1].end,
                sample_text=" ".join(w.text for w in grp)[:180],
            )
        # Temporarily store candidate mapping via unknown until confirmed by user
        for w in grp:
            tagged.append(w.model_copy(update={"speaker": "unknown"}))
    return tagged, [previews[k] for k in sorted(previews)]


def map_clusters_to_roles(
    groups: list[list[Word]],
    labels: list[int],
    *,
    candidate_cluster: Literal["SPEAKER_0", "SPEAKER_1"],
) -> list[Word]:
    """Map diarised cluster IDs to interviewer/candidate after user confirms sample clip."""
    out: list[Word] = []
    for grp, lbl in zip(groups, labels, strict=True):
        cid = f"SPEAKER_{lbl}"
        role: SpeakerRole = "candidate" if cid == candidate_cluster else "interviewer"
        for w in grp:
            out.append(w.model_copy(update={"speaker": role}))
    return sorted(out, key=lambda w: (w.start, w.end))


def export_sample_clip(
    audio_16k: np.ndarray,
    cluster: SpeakerCluster,
    output_path: Path,
    *,
    sample_rate: int = 16_000,
    max_duration_s: float = 8.0,
) -> Path:
    """Save a short WAV preview clip so the user can confirm which voice is the candidate (FR-15)."""
    i0 = max(0, int(cluster.start_s * sample_rate))
    end_s = min(cluster.end_s, cluster.start_s + max_duration_s)
    i1 = min(len(audio_16k), max(i0 + 1, int(end_s * sample_rate)))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output_path), audio_16k[i0:i1], sample_rate, subtype="PCM_16")
    return output_path
