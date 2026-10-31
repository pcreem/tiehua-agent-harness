"""Rebuild Chroma vector store with multilingual embedding model."""

import json
import shutil
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
VECTOR_DIR = BASE_DIR / "data" / "vectorstore"
PROCESSED_DIR = BASE_DIR / "data" / "processed"

# Remove old vector store
if VECTOR_DIR.exists():
    shutil.rmtree(VECTOR_DIR)
VECTOR_DIR.mkdir(parents=True, exist_ok=True)

# Load documents
docs = []
p = PROCESSED_DIR / "attractions.json"
if p.exists():
    data = json.load(open(p, encoding="utf-8"))
    for a in data.get("attractions", []):
        text = f"{a.get('name','')} {a.get('city','')} {a.get('district','')} {a.get('category','')} {' '.join(a.get('tags',[]))} {a.get('description','')}"
        docs.append({"id": f"attr_{a.get('id')}", "text": text, "meta": {"type": "attraction", "name": a.get("name"), "city": a.get("city")}})

print(f"Loaded {len(docs)} documents")

# Build vector store with new model
import chromadb
from sentence_transformers import SentenceTransformer

client = chromadb.PersistentClient(path=str(VECTOR_DIR))
col = client.create_collection("tourism")

model = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")
texts = [d["text"] for d in docs]
embs = model.encode(texts, show_progress_bar=True).tolist()
ids = [d["id"] for d in docs]
metas = [d["meta"] for d in docs]

batch = 5000
for i in range(0, len(docs), batch):
    col.add(
        ids=ids[i:i+batch],
        documents=texts[i:i+batch],
        embeddings=embs[i:i+batch],
        metadatas=metas[i:i+batch],
    )

print(f"Vector store rebuilt with {col.count()} documents")
print(f"Model: paraphrase-multilingual-MiniLM-L12-v2")