"""Small bilingual FAQ corpus with vector retrieval and conservative answer policy."""
from __future__ import annotations

import hashlib
import math
import os
import re
import warnings
from collections import Counter

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_community.vectorstores import FAISS

# All prices are fictional, explicitly scoped to an inspection, not a repair quote.
FAQ = [
    ("inspection", "Inspection fee / visit charge / diagnostic fee / visit fees / inspection cost / विजिट फीस / जांच शुल्क",
     "The fictional inspection visit charge is INR 299. Parts and repair labour are not included; a technician must assess those separately."),
    ("hours", "Business hours / opening hours / working hours / service hours / खुलने का समय / timings",
     "Mock service hours are 09:00–18:00 IST, Monday through Saturday."),
    ("slots", "Time slots / appointment windows / available hours / slot timings / समय स्लॉट / visit windows",
     "The standard windows are 09:00-11:00, 11:00-13:00, 14:00-16:00 and 16:00-18:00 IST. Actual availability must be checked in the scheduler."),
    ("coverage", "Service coverage / service area / serviced appliances / which appliances / supported appliances / कौन से उपकरण",
     "The mock service covers refrigerators, washing machines, air conditioners and microwaves."),
    ("cancellation", "Cancellation fee / cancel charge / cancellation policy / रद्द करने का शुल्क",
     "The fictional policy has no cancellation fee before the technician departs; a human handles exceptions."),
    ("payment", "Payment methods / pay by cash / UPI / payment options / भुगतान",
     "The mock service accepts cash or UPI after an inspection."),
]
PATTERNS = {
    "inspection": r"\b(?:inspection|visit|diagnostic)\s+(?:fee|fees|charge|charges|cost|price)\b|विजिट फीस|जांच शुल्क|inspection ka (?:charge|kharcha)",
    "hours": r"\b(?:business|opening|working|service)\s+hours\b|खुलने का समय",
    "slots": r"\b(?:time slots?|appointment windows?|slot timings?|visit windows?)\b|समय स्लॉट",
    "coverage": r"\b(?:service coverage|service area|which appliances|supported appliances|serviced appliances)\b|कौन से उपकरण",
    "cancellation": r"\b(?:cancellation fee|cancel charge|cancellation policy)\b|रद्द करने का शुल्क",
    "payment": r"\b(?:payment methods?|pay by cash|upi|payment options?)\b|भुगतान",
}
PRICE_QUERY = r"\b(?:cost|price|quote|charge|charges|fees?|labou?r|how much|kitna|kharcha|paise)\b|कितना|कीमत|खर्च|शुल्क|पैसे"
UNKNOWN = "I do not have a verified answer for that in the FAQ or price list. I will refer it to a human."

class HashEmbeddings(Embeddings):
    """Stable signed feature hashing; no API, Python hash seed or downloads.

    This is a lexical baseline, not a pretrained semantic embedding model.
    The optional Hugging Face backend below is the semantic implementation.
    """
    dimension = 768

    def _vector(self, text: str) -> list[float]:
        tokens = re.findall(r"[^\W_]+", text.casefold(), flags=re.UNICODE)
        features = tokens + [f"{a}_{b}" for a, b in zip(tokens, tokens[1:])]
        vec = [0.0] * self.dimension
        for word, count in Counter(features).items():
            digest = hashlib.blake2b(word.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "little") % self.dimension
            sign = 1 if digest[-1] & 1 else -1
            vec[index] += sign * (1 + math.log(count))
        norm = math.sqrt(sum(v*v for v in vec)) or 1.0
        return [v/norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)

class KnowledgeBase:
    def __init__(self, mode: str | None = None):
        mode = (mode or os.getenv("EMBEDDING_MODE", "hash")).lower()
        self.mode = "hash"
        embeddings = HashEmbeddings()
        if mode == "hf":
            try:
                from langchain_huggingface import HuggingFaceEmbeddings
                embeddings = HuggingFaceEmbeddings(
                    model_name=os.getenv("HF_EMBEDDING_MODEL",
                        "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"),
                    model_kwargs={"device": "cpu"}, encode_kwargs={"normalize_embeddings": True})
                self.mode = "hf"
            except Exception as exc:
                warnings.warn(f"Hugging Face unavailable ({type(exc).__name__}); using hash embeddings.")
        docs = [Document(page_content=f"{question}\n{answer}",
                         metadata={"id": ident, "question": question, "answer": answer})
                for ident, question, answer in FAQ]
        try:
            self.store = FAISS.from_documents(docs, embeddings)
        except Exception:
            # If first semantic embed call fails (e.g. model not cached), rebuild locally.
            if self.mode != "hf":
                raise
            warnings.warn("Semantic embedding failed; rebuilding with local hash embeddings.")
            self.mode = "hash"
            self.store = FAISS.from_documents(docs, HashEmbeddings())

    def answer(self, query: str) -> dict:
        text = query.casefold()
        matches = [ident for ident, pattern in PATTERNS.items() if re.search(pattern, text)]
        # Exact repair cost is NEVER implied by an inspection fee; multiple or
        # unspecified questions are handed off instead of guessing.
        ambiguous_price = bool(re.search(PRICE_QUERY, text)) and (
            len(matches) != 1 or matches[0] not in {"inspection", "cancellation"} or
            bool(re.search(r"\b(?:repair|parts?|compressor|motor|replacement|labou?r|total)\b", text)))
        if len(matches) != 1 or ambiguous_price:
            # Still retrieve candidates for the audit trail, but refuse to use
            # unrelated nearest neighbours as a factual answer.
            hits = self.store.similarity_search(query, k=2)
            return {"known": False, "answer": UNKNOWN,
                    "sources": [], "retrieved": [d.metadata["id"] for d in hits],
                    "embedding_mode": self.mode}
        results = self.store.similarity_search_with_score(query, k=len(FAQ))
        for doc, distance in results:
            if doc.metadata["id"] == matches[0]:
                return {"known": True, "answer": doc.metadata["answer"],
                        "sources": [doc.metadata["id"]],
                        "retrieved": [d.metadata["id"] for d, _ in results[:2]],
                        "distance": round(float(distance), 4), "embedding_mode": self.mode}
        return {"known": False, "answer": UNKNOWN, "sources": [],
                "retrieved": [], "embedding_mode": self.mode}
