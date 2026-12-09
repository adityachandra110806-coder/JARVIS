"""P4 (2026-12-10): improved LEXICAL memory search (TF-IDF over word stems + char 3-5-grams).

Honest scope: lexical (improved), NOT semantic. The synonym test below pins the limit that
remains until a real embedding model exists."""
import json
import sqlite3

from jarvis_platform.memory import (HashEmbedder, LexicalTfidfEmbedder, MemoryItem, MemoryType,
                                    SQLiteMemory)
from jarvis_platform.memory.base import normalize_text, stem, tokenize
from jarvis_platform.memory.sqlite_store import LEGACY_EMBEDDER_ID
from jarvis_platform.tools import memory_recall

CORPUS = {
    "car": "car repair notes: brake pads replaced, oil changed",
    "garden": "garden watering schedule for the tomatoes",
    "taxes": "tax return paperwork and receipts for the accountant",
    "cafe": "Café opening hours and the coffee menu",
    "deploy": "deploying the docker containers to the staging server",
    "auto": "automobile repair shop on main street",
    "meeting": "notes from the meeting with the landlord about the lease",
}
# (query, the one relevant key) -- none of these is a synonym-only match.
QUERIES = [("fix the car", "car"), ("repairing cars", "car"), ("cafe menu", "cafe"),
           ("deployment of containers", "deploy"), ("water the tomato garden", "garden"),
           ("taxes receipt", "taxes"), ("the notes of the meeting", "meeting")]


def store(embedder=None, path=":memory:"):
    m = SQLiteMemory(path, embedder=embedder)
    for k, v in CORPUS.items():
        m.put(MemoryItem(MemoryType.SEMANTIC, "n", k, v))
    return m


def rank(m, query, want):
    keys = [i.key for i in m.search(MemoryType.SEMANTIC, "n", query, len(CORPUS))]
    return keys.index(want) + 1


def test_default_embedder_is_lexical_tfidf_not_the_hash_fake():
    m = SQLiteMemory()
    assert isinstance(m.embedder, LexicalTfidfEmbedder)
    assert "NOT SEMANTIC" in LexicalTfidfEmbedder.__doc__
    assert "vehicle" in LexicalTfidfEmbedder.__doc__ and "TEST FAKE" in HashEmbedder.__doc__


def test_normalization_and_stemming():
    assert normalize_text("Café ÉLAN") == "cafe elan"
    assert [stem(w) for w in ("repairing", "repairs", "repaired", "cars", "notes", "fixes",
                              "running", "class", "status")] == \
        ["repair", "repair", "repair", "car", "note", "fix", "run", "class", "status"]
    assert tokenize("The notes of the meeting") == ["note", "meet"]   # stopwords dropped


def test_fix_the_car_finds_car_repair_notes_first():
    r = store().search(MemoryType.SEMANTIC, "n", "fix the car", 3)
    assert r[0].key == "car" and r[0].score > r[1].score


def test_ranks_better_than_hash_embedder_on_fixed_corpus():
    lex, fake = store(), store(HashEmbedder())
    lex_ranks = [rank(lex, q, w) for q, w in QUERIES]
    fake_ranks = [rank(fake, q, w) for q, w in QUERIES]
    mrr = lambda rs: sum(1.0 / r for r in rs) / len(rs)
    assert lex_ranks == [1] * len(QUERIES)                  # every relevant note ranked first
    assert sum(r == 1 for r in fake_ranks) < len(QUERIES)   # the hash fake misses some
    assert mrr(lex_ranks) > mrr(fake_ranks)
    assert rank(fake, "fix the car", "car") > 1             # "the" noise beats the real match


def test_synonyms_still_do_not_match_documented_limit():
    """KNOWN LIMIT (not a regression): lexical search has no idea that vehicle == automobile.
    When a real embedding model is plugged in, this test should be changed to expect a match."""
    m = store()
    hit = {i.key: i.score for i in m.search(MemoryType.SEMANTIC, "n", "vehicle fix", 10)}
    assert hit["auto"] < 0.05


def test_document_frequencies_follow_writes_upserts_and_forgets():
    m = store()

    def df_table():
        return dict(m._c.execute("SELECT feature, df FROM memory_df").fetchall())

    def recomputed():
        counts = {}
        for (emb,) in m._c.execute("SELECT embedding FROM memory"):
            for f in json.loads(emb):
                counts[f] = counts.get(f, 0) + 1
        return counts

    assert df_table() == recomputed() and df_table()["w:repair"] == 2
    m.put(MemoryItem(MemoryType.SEMANTIC, "n", "car", "tyre pressure log"))   # upsert replaces
    assert df_table() == recomputed() and df_table()["w:repair"] == 1
    assert m.forget(MemoryType.SEMANTIC, "n", "auto")
    assert df_table() == recomputed() and "w:repair" not in df_table()


def _legacy_db(path, items):
    """A memory DB exactly as the pre-P4 store wrote it: no `embedder` column, HashEmbedder(64)."""
    c = sqlite3.connect(path)
    c.execute("""CREATE TABLE memory (
        id TEXT NOT NULL, type TEXT NOT NULL, namespace TEXT NOT NULL, key TEXT NOT NULL,
        value TEXT NOT NULL, metadata TEXT NOT NULL, embedding TEXT NOT NULL,
        created_at REAL NOT NULL, updated_at REAL NOT NULL, expires_at REAL,
        PRIMARY KEY (type, namespace, key))""")
    h = HashEmbedder()
    for i, (k, v) in enumerate(items.items()):
        c.execute("INSERT INTO memory VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (f"mem_{i}", "semantic", "n", k, v, "{}", json.dumps(h.embed(v)), 1.0, 1.0, None))
    c.commit()
    c.close()


def test_legacy_rows_are_migrated_on_open_and_search_well(tmp_path):
    path = str(tmp_path / "old.db")
    _legacy_db(path, CORPUS)
    m = SQLiteMemory(path)
    assert m.last_migration == len(CORPUS)
    ids = {r[0] for r in m._c.execute("SELECT DISTINCT embedder FROM memory")}
    assert ids == {m.embedder.id}
    assert all(rank(m, q, w) == 1 for q, w in QUERIES)
    got = m.get(MemoryType.SEMANTIC, "n", "car")
    assert got.id == "mem_0" and got.value == CORPUS["car"] and got.created_at == 1.0   # data kept
    m.close()
    again = SQLiteMemory(path)
    assert again.last_migration == 0                       # migrated once, not every open
    assert rank(again, "fix the car", "car") == 1
    again.close()


def test_switching_embedders_reembeds_both_ways(tmp_path):
    path = str(tmp_path / "m.db")
    store(path=path).close()
    back = SQLiteMemory(path, embedder=HashEmbedder())     # e.g. a dense model plugged in later
    assert back.last_migration == len(CORPUS)
    assert {r[0] for r in back._c.execute("SELECT DISTINCT embedder FROM memory")} == {"hash-64"}
    assert back.search(MemoryType.SEMANTIC, "n", "docker containers", 1)[0].key == "deploy"
    back.close()
    fwd = SQLiteMemory(path)
    assert fwd.last_migration == len(CORPUS) and rank(fwd, "repairing cars", "car") == 1
    assert LEGACY_EMBEDDER_ID == "hash-64"


def test_memory_recall_tool_says_lexical_not_semantic():
    desc = memory_recall.TOOLS[0]["description"]
    assert "NOT semantic" in desc and "vehicle" in desc and "by meaning" not in desc
