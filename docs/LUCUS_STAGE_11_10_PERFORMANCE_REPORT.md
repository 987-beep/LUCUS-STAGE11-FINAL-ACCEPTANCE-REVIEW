# LUCUS — Milestone 11.10: Performance, Resource & Stability Report

**Repository:** `A:\L\LUCUS\work\lucus`  
**Branch:** `stage3/local-only-security` | **HEAD:** `4981b5108a8a2f6cc20c6aedbf74cccfc0a1eb87`  
**Status:** **PASS**

## 1. Measured Host Metrics (Intel i3-6100T, 16 GB RAM, 3 GiB Reserve)
- **Memory & Proactive Store Boot:** `721.43 ms`
- **SQLite Backup (25 memory rows + proactive DB):** `327.98 ms`
- **Redacted Diagnostics Export:** `75.98 ms`
- **Graceful Shutdown (worker stop + DB close):** `47.85 ms`
- **Process RSS:** `25.3 MB` start -> `29.6 MB` end (`+4.3 MB` delta over 2.0s sustained proactive worker + backup + diagnostics)
- **Available Host RAM:** `6.01 GB` (above `3 GiB` reserve)
- **TTS Synthesis Latency (SAPI):** `957.9 ms` (`86,890` bytes WAV)
- **Screenshot Capture Latency (`mss`):** `135.9 ms` (`768x432` PNG)
- **Invariants:** Single active LLM enforced (`ModelLifecycleManager`), zero hidden-tab polling, bounded queues/histories, lightweight SVG/CSS companion.
