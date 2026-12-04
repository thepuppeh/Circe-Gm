# Dev.8 retrieval audit

## Dev.9 real campaign follow-up

The dev.9 comparison used a scratch copy of an earlier isolated smoke campaign with 13 processed public event summaries and the installed Ollama `embeddinggemma` model. The source database was opened read-only. Six questions had known supporting turns. Four unrelated questions tested abstention. Each case ran five times with a warm query-vector cache. The numbers below measure the production event-ranking path. SQLite still supplies the character records, and those records can answer some questions even when event search misses.

| Backend | Supporting turn in first three | Unrelated questions with no event | Warm p50 / p95 | Bridge process RSS |
|---|---:|---:|---:|---:|
| SQLite | 2/6 | 4/4 | 3.31 / 4.19 ms | 105 MiB |
| LanceDB hybrid | 6/6 | 4/4 | 10.29 / 11.54 ms | 108 MiB |

The first build with real embeddings took 3.15 seconds. Loading the indexing stack increased bridge process RSS from about 25 MiB to 113 MiB in that run. Warm RSS above comes from sequential measurements in the same process, with LanceDB already loaded for both. It excludes Ollama. With the original similarity cutoff both routes found 2/6 targets. The dev.9 gain on this small corpus comes from the calibrated LanceDB relevance cutoff. The long-history regression separately demonstrates finding an old memory beyond SQLite's bounded candidate window. These results do not establish precision for a larger campaign or another embedding model.

Two narration probes used the same saved campaign and `circe-rp`. The SQLite draft misidentified Varek. LanceDB supplied the correct identity, though its first draft also assigned dialogue to the player. A continuity revision removed the invented dialogue and retained the correct identity, but added an unsupported personality inference. The Alden drafts were expressive and retained his maritime background, but included unsupported career details even with review. The 16,384-token run received the same 3.8–4.6k serialized characters as the 8,192-token LanceDB run. Review runs took about 16–19 seconds versus about 5 seconds for the two unreviewed warm LanceDB runs. A larger window showed no demonstrated benefit on these inputs. Keep the existing default window and leave review opt-in.

## Existing retrieval

| Area | Existing implementation |
|---|---|
| Campaign history | SQLite FTS5 with Porter stemming and Unicode tokenization. BM25 ranks summaries and effective transcript terms. Derived event groups collapse repetitive summaries into one ranked candidate. Insert, update, and delete triggers keep FTS and group membership synchronized with effective turns. |
| Campaign SQL | Indexes scope turns by campaign and processing state, entity reads by campaign and update order, aliases by label, graph links by target, scene history by scene and step, and evidence by source turn and entity. |
| Semantic memory | Ollama vectors are optional. SQLite stores event vectors by turn and model and profile vectors by entity, model, and content digest. Queries also use a bounded in-process vector cache. Event changes invalidate the old vector. Profile reuse requires a matching digest. Search falls back to relevant keyword results if Ollama is unavailable. |
| Rulebooks | A separate SQLite database uses WAL, FTS5, an index on passages by book, and incremental PDF scans keyed by file timestamp, size, and category. Passage search combines AND and OR candidates, then scores direct coverage and proximity, applies public or adventure access filters, and deduplicates by page. The bridge caches repeated queries. |

This refinement reuses a campaign's normalized label snapshot within a retrieval, adds partial indexes for unresolved events and nonempty private hooks, and adds a model-first event embedding index. Current scene events and older unresolved events use separate indexed top-N queries. Profile vector reads are limited to the requested entity IDs. After embedding calls, Circe checks that the SQLite source still matches before returning a hit. It drops a candidate changed or invalidated during the call. Corrections, deletions, and undo continue to use SQLite's authoritative transcript and audit.

## Before and after

The existing `tests/stress_memory.py` benchmark used 10,000 synthetic exchanges, 80 scenes, four campaigns, and no model calls. The table shows the median of the per-run p50 and p95 from three alternating baseline and updated runs on the same host. Lower is faster. Each build passed all **480** assertions for route accuracy, isolation, and expected results, with identical returned context sizes.

| Route | Before p50 | After p50 | Before p95 | After p95 |
|---|---:|---:|---:|---:|
| Current scene | 5.60 ms | 4.59 ms | 9.20 ms | 9.39 ms |
| Specific recall | 7.24 ms | 5.89 ms | 11.96 ms | 10.91 ms |
| Frequent-term recall | 15.74 ms | 15.56 ms | 20.69 ms | 19.04 ms |
| No match | 9.83 ms | 8.18 ms | 14.82 ms | 12.31 ms |

Current-scene p95 was slightly higher in this sample. The populated SQLite file grew from 5,300,224 to 5,316,608 bytes, about 16 KiB.

| Focused wall-clock test | Before p50 / p95 | After p50 / p95 | Accuracy |
|---|---:|---:|---|
| Scene snapshot with 20,004 open-event records, half of older records resolved | 6.51 / 10.56 ms | 1.05 / 1.93 ms | 100/100 exact ordered results per build |
| Read and score 128 profiles from 6,000 cached 384-dimensional vectors | 37.17 / 44.17 ms | 11.59 / 15.99 ms | 40/40 exact score maps per build |

The focused runs use deterministic synthetic data and warm vector scores. They exclude Ollama generation, PDF extraction, and disk or GPU behavior on another machine.

## LanceDB evaluation

LanceDB 0.41.0 was installed in a disposable virtual environment under the repository's ignored output directory. Both backends used the same seeded 64-dimensional vectors, two interleaved campaigns, and 40 queries per size. Twenty targets were old and twenty recent. Recall@10 compares candidates to full, same-campaign exact cosine search. The SQLite run uses Circe's current bounded event candidate and cached-vector scoring path. The LanceDB run uses IVF_FLAT with 16 of 32 partitions at 10,000 rows and 64 of 128 at 100,000, plus same-campaign prefiltering and SQLite validation. The benchmark isolates semantic candidate selection from lexical scoring, similarity thresholds, embedding generation, and narration. It measures candidate recall on synthetic data, so it does not establish campaign answer accuracy. [LanceDB vector query API](https://lancedb.github.io/lancedb/python/python/)

| Exchanges | Backend | Recall@10 | Older targets found | p50 / p95 | Search peak RSS | Total storage | Vector build |
|---:|---|---:|---:|---:|---:|---:|---:|
| 10,000 | SQLite | 12.25% | 0/20 | 186.37 / 194.01 ms | 46 MiB | 19.91 MiB | 0.68 s |
| 10,000 | LanceDB + SQLite | 84.25% | 20/20 | 12.82 / 36.46 ms | 145 MiB | 11.52 MiB | 1.67 s |
| 100,000 | SQLite | 5.50% | 0/20 | 1,674.14 / 1,739.04 ms | 80 MiB | 198.25 MiB | 4.77 s |
| 100,000 | LanceDB + SQLite | 90.00% | 20/20 | 12.55 / 17.60 ms | 287 MiB | 114.20 MiB | 3.03 s |

Both backends found all 20 recent targets at both sizes. Search RSS is peak whole-process resident memory sampled every 10 ms. Build RSS was 41/74 MiB for SQLite and 127/270 MiB for LanceDB at the two sizes. Storage includes the authoritative SQLite database and whichever vector store each run used, measured before mutations. The LanceDB sidecar alone occupied 5.29/52.90 MiB. SQLite transcript and FTS seeding took approximately 3–4 s at 10,000 and 12 s at 100,000, separately from vector construction. These are local wall-clock measurements, including concurrent test load.

Both sizes passed correction and deletion checks. SQLite invalidated both old vectors in the transaction. The LanceDB probe deliberately left outdated rows in the sidecar first. SQLite validation rejected the deleted ID and the corrected ID's old fingerprint immediately. Index catch-up took 77/23 ms for the two-row change. After reopening the sidecar the corrected row became searchable again, and the deleted row stayed absent. The test deliberately reused the corrected row's vector to exercise fingerprint replacement without an embedding model call.

**Recommendation:** Keep SQLite as the sole production backend for dev.8. The measured coverage and large-corpus latency justify further evaluation of an opt-in LanceDB index, with real campaign embeddings and failure/recovery tests before shipping. The higher process RAM and the need to coordinate two stores matter on machines that also run Ollama and ComfyUI. The benchmark script lives in `tests/benchmark_lancedb.py` and is separate from the production runtime and test discovery.

If a later release prototypes LanceDB, keep it a disposable index of vector and metadata keys scoped to campaign, model, source ID, and content fingerprint. Make corrections, deletes, undo, and restore durable in SQLite first. Queue index updates from the same SQLite transaction and check candidate fingerprints and visibility against current SQLite rows before ranking or exposing text. Prefilter by campaign and model in the vector index, then refill or fall back to SQLite when candidates fail validation. A stale side index must never supply narration text or expose a removed result. Rebuild the index from SQLite after a restore and measure recall against exact search before enabling it. [Lance filtering](https://lance.org/guide/vector_search/) · [Lance index coverage and maintenance](https://lance.org/guide/indexing/)
