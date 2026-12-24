import pytest
from langchain_core.documents import Document

from app.core.errors import Unauthorized
from app.core.security import (
    create_access_token, decode_token, hash_password, verify_password,
)
from app.services.ingestion import make_collection_name
from app.services.retrieval import rrf_merge


def test_password_hash_roundtrip():
    h = hash_password("secret")
    assert h != "secret"
    assert verify_password("secret", h)
    assert not verify_password("wrong", h)
    assert not verify_password("secret", "not-a-hash")


def test_token_roundtrip_and_tamper():
    assert decode_token(create_access_token(42)) == 42
    with pytest.raises(Unauthorized):
        decode_token(create_access_token(42) + "x")


def test_collection_name_depends_on_ids_not_filename():
    a = make_collection_name(1, "11111111-2222-3333-4444-555555555555")
    b = make_collection_name(2, "11111111-2222-3333-4444-555555555555")
    assert a != b
    assert 3 <= len(a) <= 63 and a == a.lower()


def test_rrf_merge_rewards_agreement_and_dedupes():
    d = lambda t: Document(page_content=t)
    merged = rrf_merge([[d("a"), d("b"), d("c")], [d("b"), d("d")]])
    texts = [x.page_content for x in merged]
    assert texts[0] == "b"  # ranked well in both lists
    assert sorted(texts) == ["a", "b", "c", "d"]
