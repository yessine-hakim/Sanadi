from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.utils import timezone
from pgvector.django import CosineDistance

from psychology.models import EMBEDDING_DIMENSIONS, KnowledgeChunk, PatientMemory


def _vec(*head: float) -> list[float]:
    return list(head) + [0.0] * (EMBEDDING_DIMENSIONS - len(head))


def _chunk(key: str) -> KnowledgeChunk:
    return KnowledgeChunk(
        chunk_key=key,
        text="t",
        embedding=_vec(1.0),
        source="s",
        category="c",
        language="en",
        content_kind="k",
        ingested_at=timezone.now(),
    )


class VectorModelTests(TestCase):
    def _user(self, name: str):
        return get_user_model().objects.create_user(username=name, email=f"{name}@example.com", password="x")

    def _memory(self, user, text: str, vec: list[float]) -> PatientMemory:
        return PatientMemory.objects.create(
            patient=user, text=text, embedding=vec, created_at=timezone.now()
        )

    def test_extension_and_columns_exist(self):
        with connection.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
            self.assertIsNotNone(cur.fetchone())
        for model in (KnowledgeChunk, PatientMemory):
            self.assertEqual(model._meta.get_field("embedding").dimensions, EMBEDDING_DIMENSIONS)

    def test_knowledge_chunk_key_is_unique(self):
        _chunk("a").save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            _chunk("a").save()

    def test_deleting_a_user_deletes_their_memories(self):
        a, b = self._user("a"), self._user("b")
        self._memory(a, "mine", _vec(1.0))
        keep = self._memory(b, "theirs", _vec(1.0))
        a.delete()
        self.assertEqual(list(PatientMemory.objects.all()), [keep])

    def test_memory_round_trip_nearest_first(self):
        user = self._user("a")
        self._memory(user, "far", _vec(0.0, 1.0))
        self._memory(user, "near", _vec(1.0, 0.1))
        self._memory(user, "mid", _vec(1.0, 1.0))
        got = PatientMemory.objects.order_by(CosineDistance("embedding", _vec(1.0)))
        self.assertEqual([m.text for m in got], ["near", "mid", "far"])
