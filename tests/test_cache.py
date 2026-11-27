import numpy as np
import pytest

from caselink import encode, serve
from caselink.corpus import Titles


def test_only_public_community_is_cached(monkeypatch, tmp_path):
    monkeypatch.setattr(encode, "WORK", tmp_path)
    calls = []

    def model(texts):
        calls.append(texts)
        return np.ones((len(texts), 384), dtype=np.float32) / 20

    public = Titles(["1", "2"], ["One", "Two"])
    for _ in range(2):
        serve.create_queue("wordpress", public, model, tmp_path / "sample.sqlite")
    assert calls == [public.texts]
    assert len(list((tmp_path / "vectors").glob("*.npy"))) == 1
    for _ in range(2):
        serve.create_queue("local", public, model, tmp_path / "private.sqlite")
    assert len(calls) == 3
    assert len(list((tmp_path / "vectors").glob("*.npy"))) == 1
    assert not list((tmp_path / "vectors").glob("*.part"))


def test_invalid_vectors_never_replace_valid_cache(tmp_path):
    here = tmp_path / "v.npy"
    good = np.ones((8, 384), dtype=np.float32)
    encode.save_vectors(here, good)
    with pytest.raises(ValueError):
        encode.save_vectors(here, np.full((8, 384), np.nan))
    np.testing.assert_array_equal(np.load(here, allow_pickle=False), good)
