"""Phase 2 tests: multi-threaded vote and comment concurrency invariants."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import threading

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import create_access_token
from app.config import Settings
from app.models import Comment, Post, Vote
from tests.conftest import create_test_post, create_test_user


def test_concurrent_same_user_vote_race(
    app: FastAPI,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """20 threads toggling vote with the same JWT produce zero 500s and exact vote_count."""
    student = create_test_user(db_session, email="racer@campus.test")
    post = create_test_post(db_session, author_id=student.id)
    headers = {"Authorization": f"Bearer {create_access_token(student, test_settings)}"}

    worker_count = 20
    barrier = threading.Barrier(worker_count)

    def vote_worker() -> int:
        with TestClient(app) as thread_client:
            barrier.wait()
            resp = thread_client.post(f"/api/posts/{post.id}/vote", headers=headers)
            return resp.status_code

    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        statuses = list(pool.map(lambda _: vote_worker(), range(worker_count)))

    assert all(code == 200 for code in statuses)

    db_session.expire_all()
    actual_vote_rows = db_session.scalar(
        select(func.count(Vote.id)).where(Vote.post_id == post.id)
    )
    refreshed_post = db_session.get(Post, post.id)
    assert refreshed_post is not None
    assert actual_vote_rows <= 1
    assert refreshed_post.vote_count == actual_vote_rows


def test_concurrent_multi_user_hot_post_votes(
    app: FastAPI,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """20 distinct users voting simultaneously produce vote_count == 20 == COUNT(votes)."""
    author = create_test_user(db_session, email="author@campus.test")
    post = create_test_post(db_session, author_id=author.id)

    voters = [
        create_test_user(db_session, email=f"voter_{i}@campus.test")
        for i in range(20)
    ]
    tokens = [create_access_token(voter, test_settings) for voter in voters]

    barrier = threading.Barrier(len(tokens))

    def vote_worker(token: str) -> tuple[int, bool]:
        with TestClient(app) as thread_client:
            barrier.wait()
            resp = thread_client.post(
                f"/api/posts/{post.id}/vote",
                headers={"Authorization": f"Bearer {token}"},
            )
            return resp.status_code, resp.json()["voted"]

    with ThreadPoolExecutor(max_workers=len(tokens)) as pool:
        results = list(pool.map(vote_worker, tokens))

    assert all(code == 200 and voted is True for code, voted in results)

    db_session.expire_all()
    actual_vote_rows = db_session.scalar(
        select(func.count(Vote.id)).where(Vote.post_id == post.id)
    )
    refreshed_post = db_session.get(Post, post.id)
    assert refreshed_post is not None
    assert actual_vote_rows == 20
    assert refreshed_post.vote_count == 20


def test_concurrent_comments_counter_consistency(
    app: FastAPI,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """15 concurrent comments increment posts.comment_count to exactly 15."""
    student = create_test_user(db_session, email="commenter@campus.test")
    post = create_test_post(db_session, author_id=student.id)
    headers = {"Authorization": f"Bearer {create_access_token(student, test_settings)}"}

    worker_count = 15
    barrier = threading.Barrier(worker_count)

    def comment_worker(idx: int) -> int:
        with TestClient(app) as thread_client:
            barrier.wait()
            resp = thread_client.post(
                f"/api/posts/{post.id}/comments",
                headers=headers,
                json={"body": f"Concurrent comment #{idx}"},
            )
            return resp.status_code

    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        statuses = list(pool.map(comment_worker, range(worker_count)))

    assert all(code == 201 for code in statuses)

    db_session.expire_all()
    actual_comments = db_session.scalar(
        select(func.count(Comment.id)).where(Comment.post_id == post.id)
    )
    refreshed_post = db_session.get(Post, post.id)
    assert refreshed_post is not None
    assert actual_comments == worker_count
    assert refreshed_post.comment_count == worker_count
