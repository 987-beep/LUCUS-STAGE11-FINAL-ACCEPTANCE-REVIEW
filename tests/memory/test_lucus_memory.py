"""Tests for Stage 4.2 LucusMemoryStore."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from openjarvis.memory.lucus_memory import (
    LucusMemoryStore,
    MemorySecurityError,
    format_memory_context,
)


class TestLucusMemoryStore(unittest.TestCase):
    def test_crud_backup_and_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "mem.db"
            store = LucusMemoryStore(db)
            mid = store.add("User prefers concise answers", provenance="user_explicit")
            records = store.inspect_all()
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0].provenance, "user_explicit")

            self.assertTrue(store.edit(mid, "User prefers concise bullet points"))
            exported = store.export_all()
            self.assertEqual(exported[0]["content"], "User prefers concise bullet points")

            ctx = format_memory_context(store.inspect_all())
            self.assertTrue(ctx.startswith("<memory_context>"))
            self.assertTrue(ctx.endswith("</memory_context>"))

            bak = store.backup_to(Path(tmp) / "mem.bak")
            self.assertTrue(bak.exists())

            self.assertTrue(store.delete(mid))
            self.assertEqual(store.inspect_all(), [])

    def test_rejects_secrets_in_memory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = LucusMemoryStore(Path(tmp) / "mem.db")
            with self.assertRaises(MemorySecurityError):
                store.add("sk-1234567890abcdef1234567890")


if __name__ == "__main__":
    unittest.main()
