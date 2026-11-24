"""单镜 A/B（``h3.ab``）的纯逻辑测试。"""

from __future__ import annotations

from pathlib import Path

from h3 import ab


def test_candidate_seed_steps():
    assert ab.candidate_seed(100, 0) == 100
    assert ab.candidate_seed(100, 2) == 302
    assert ab.candidate_seed(100, 2, 10) == 120


def test_pick_best_prefers_higher_motion():
    cands = [
        ab.Candidate(0, 1, Path("a.mp4"), None, 2.0),
        ab.Candidate(1, 2, Path("b.mp4"), None, 9.0),
        ab.Candidate(2, 3, Path("c.mp4"), None, 4.0),
    ]
    assert ab.pick_best(cands).index == 1


def test_pick_best_skips_failed_and_breaks_ties_early():
    cands = [
        ab.Candidate(0, 1, None, None, None),
        ab.Candidate(1, 2, Path("b.mp4"), None, 5.0),
        ab.Candidate(2, 3, Path("c.mp4"), None, 5.0),
    ]
    assert ab.pick_best(cands).index == 1


def test_pick_best_returns_none_when_all_failed():
    assert ab.pick_best([ab.Candidate(0, 1, None, None, None)]) is None
