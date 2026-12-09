"""Production dependency factory for the invoice RAG pipeline."""

from __future__ import annotations

from langchain_aws import BedrockEmbeddings, ChatBedrockConverse
from langchain_text_splitters import RecursiveCharacterTextSplitter
from qdrant_client import QdrantClient

from app_config import BEDROCK_REGION, QDRANT_DIR
from agents.rag_agents.augmentation_agent import AugmentationAgent
from agents.rag_agents.generation_agent import GenerationAgent
from agents.rag_agents.indexing_agent import IndexingAgent
from agents.rag_agents.rag_graph import build_rag_graph
from agents.rag_agents.reflection_agent import ReflectionAgent
from agents.rag_agents.retrieval_agent import RetrievalAgent


EMBEDDING_MODEL = "amazon.titan-embed-text-v1"
CHAT_MODEL = "global.amazon.nova-2-lite-v1:0"


def create_rag_graph():
    llm = ChatBedrockConverse(model_id=CHAT_MODEL, region_name=BEDROCK_REGION)
    embeddings = BedrockEmbeddings(model_id=EMBEDDING_MODEL, region_name=BEDROCK_REGION)
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=500,
        chunk_overlap=50,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    QDRANT_DIR.mkdir(parents=True, exist_ok=True)
    qdrant = QdrantClient(path=str(QDRANT_DIR))
    indexer = IndexingAgent(
        splitter=splitter,
        embedding_model=embeddings,
        qdrant_client=qdrant,
        collection_name="invoice_audit",
        embedding_model_key=EMBEDDING_MODEL,
        embedding_dimension=1536,
        create_payload_indexes=True,
    )
    retriever = RetrievalAgent(indexing_agent=indexer)
    graph = build_rag_graph(
        indexer=indexer,
        retriever=retriever,
        augmenter=AugmentationAgent(llm=llm),
        generator=GenerationAgent(model=f"bedrock/converse/{CHAT_MODEL}", region=BEDROCK_REGION),
        reflector=ReflectionAgent(llm=llm, embedding_model=embeddings),
    )
    return graph, qdrant
