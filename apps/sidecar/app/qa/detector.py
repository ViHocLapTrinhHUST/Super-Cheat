"""Rule-based question detection (task 2.6). Returns a score in [0, 1]; >= 0.5 is a question.

Only segments from the "them" channel are ever auto-answered; that rule lives in the live
pipeline, not here."""

from __future__ import annotations

import re
import unicodedata

THRESHOLD = 0.5

EN_WH = r"\b(what|why|how|when|where|which|who|whom|whose)\b"
EN_AUX_START = r"^(can|could|would|will|do|does|did|is|are|was|were|have|has|should|shall|may|might)\b"
EN_PHRASES = r"\b(tell me about|walk me through|explain|describe|give me an example|what do you think)\b"

VI_WORDS = (
    r"(tại sao|vì sao|như thế nào|thế nào|ra sao|làm sao|bao nhiêu|bao lâu|bao giờ|khi nào|"
    r"ở đâu|đâu là|cái gì|là gì|gì vậy|gì thế|ai là|ai đã|những gì|có phải|liệu|nghĩ sao|"
    r"giải thích|hãy cho biết|cho (anh|chị|em|tôi|mình) biết|kể (cho|về)|mô tả|trình bày|"
    r"có thể .* không|đã từng .* chưa)"
)
VI_END_PARTICLES = r"(không|chưa|à|ạ|nhỉ|hả|chứ|sao|nhé|hông|ko|k)\s*[?.!]*$"

FILLERS = {"ừ", "ờ", "à", "vâng", "dạ", "ok", "okay", "yeah", "uh", "um", "hmm", "yes", "no"}


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text).strip().lower()


def question_score(text: str) -> float:
    t = _norm(text)
    words = re.findall(r"\w+", t)
    if len(words) < 3 or all(w in FILLERS for w in words):
        return 0.0
    score = 0.0
    if t.rstrip().endswith("?"):
        score += 0.6
    # STT often drops the "?", so a clear interrogative form alone must reach the threshold.
    if re.match(EN_WH, t):
        score += 0.55
    elif re.search(EN_WH, t):
        score += 0.3
    if re.search(EN_AUX_START, t):
        score += 0.55
    if re.search(EN_PHRASES, t):
        score += 0.55
    if re.search(VI_WORDS, t):
        score += 0.55
    if re.search(VI_END_PARTICLES, t):
        score += 0.3
    # Long monologues are less likely to be a single direct question.
    if len(words) > 60:
        score -= 0.2
    return max(0.0, min(1.0, score))


def is_question(text: str) -> bool:
    return question_score(text) >= THRESHOLD
