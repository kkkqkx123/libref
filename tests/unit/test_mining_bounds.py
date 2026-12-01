"""Bounds of the sequence-mining service entry."""

from __future__ import annotations

import pytest

from libref.errors import LibrefError
from libref.services.code.mining_refresh import (
    DEFAULT_MAXLEN,
    DEFAULT_MINSUP,
    mine_job_params,
    validate_mining_params,
)

pytestmark = pytest.mark.unit


def test_default_mining_params_are_accepted() -> None:
    validate_mining_params(DEFAULT_MINSUP, DEFAULT_MAXLEN, 2)


@pytest.mark.parametrize(
    ("minsup", "maxlen", "minlen"),
    [
        (1, 10, 2),
        (2, 10, 1),
        (2, 1, 2),
        (2, 10, 11),
        (2, DEFAULT_MAXLEN + 1, 2),
    ],
)
def test_unbounded_mining_params_are_rejected(
    minsup: int, maxlen: int, minlen: int
) -> None:
    with pytest.raises(LibrefError):
        validate_mining_params(minsup, maxlen, minlen)


def test_job_params_use_the_same_bounds() -> None:
    with pytest.raises(LibrefError):
        mine_job_params("demo", "0.1", minsup=1)


def test_resolve_mining_params_fills_production_bounds() -> None:
    from libref.services.code.mining_refresh.params import (
        PRODUCTION_MAXLEN,
        PRODUCTION_MINE_PARAMS,
        PRODUCTION_MINSUP,
        PRODUCTION_TOPN,
        resolve_mining_params,
    )

    resolved = resolve_mining_params({})
    assert resolved == {
        "minsup": PRODUCTION_MINSUP,
        "minlen": 2,
        "maxlen": PRODUCTION_MAXLEN,
        "topn": PRODUCTION_TOPN,
    }
    assert resolved == {
        "minsup": PRODUCTION_MINE_PARAMS["minsup"],
        "minlen": PRODUCTION_MINE_PARAMS["minlen"],
        "maxlen": PRODUCTION_MINE_PARAMS["maxlen"],
        "topn": PRODUCTION_MINE_PARAMS["topn"],
    }
    explicit = resolve_mining_params({"minsup": 5, "topn": 7})
    assert explicit["minsup"] == 5
    assert explicit["topn"] == 7
    with pytest.raises(LibrefError):
        resolve_mining_params({"minsup": 1})
