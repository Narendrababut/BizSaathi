"""BizSaathi's own social posts: daily plan, founder approval, Facebook + Instagram posting (fake Graph API),
results, followers, sign-ups per post and learning which topics work."""

import random
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs

import httpx
import pytest
from sqlalchemy import select
from test_growth_agent import FOUNDER, founder  # noqa: F401 - fixture
from test_web import csrf_of, login, web  # noqa: F401 - fixture

from app.config import get_settings
from app.dates import to_ist
from app.founder import growth, social
from app.models import Business, SocialPost, SocialStat
from app.promote import media

NOW = datetime(2026, 12, 10, 5, 30, tzinfo=UTC)  # Thursday 11:00 IST


class FakeGraph:
    """Answers the Graph API calls social.py makes; Instagram videos finish on the second status check."""

    def __init__(self, fail: bool = False):
        self.calls: list[tuple[str, str, dict]] = []
        self.fail = fail
        self.status_checks = 0
        self.n = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.split("/", 2)[-1]
        params = dict(request.url.params) if request.method == "GET" else {
            k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.calls.append((request.method, path, params))
        if self.fail:
            return httpx.Response(500, json={"error": {"message": "down"}})
        self.n += 1
        if path.endswith("/photos"):
            return httpx.Response(200, json={"id": f"ph{self.n}", "post_id": f"page_{self.n}"})
        if path.endswith("/videos"):
            return httpx.Response(200, json={"id": f"vid{self.n}"})
        if path.endswith("/media"):
            return httpx.Response(200, json={"id": f"cont{self.n}"})
        if path.endswith("/media_publish"):
            return httpx.Response(200, json={"id": f"igm{self.n}"})
        if path.endswith("/insights"):
            metric = params.get("metric", "")
            if path.startswith("igm"):
                return httpx.Response(200, json={"data": [{"name": m, "values": [{"value": 40 if m == "views" else 3}]}
                                                          for m in metric.split(",")]})
            return httpx.Response(200, json={"data": [{"name": m, "values": [{"value": 100}]}
                                                      for m in metric.split(",")]})
        if params.get("fields") == "status_code":
            self.status_checks += 1
            return httpx.Response(200, json={"status_code": "FINISHED" if self.status_checks > 1 else "IN_PROGRESS"})
        if params.get("fields") == "followers_count":
            return httpx.Response(200, json={"followers_count": 1200 if path == "page1" else 800})
        if "reactions" in params.get("fields", ""):
            return httpx.Response(200, json={"reactions": {"summary": {"total_count": 7}},
                                             "comments": {"summary": {"total_count": 2}}, "shares": {"count": 1}})
        return httpx.Response(404, json={})


@pytest.fixture
def meta(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "meta_page_id", "page1")
    monkeypatch.setattr(s, "meta_page_token", "tok")
    monkeypatch.setattr(s, "meta_ig_id", "ig1")
    monkeypatch.setattr(media, "video", lambda png, **k: b"\x00\x00\x00\x18ftypmp42 fake video")
    g = FakeGraph()
    return g, httpx.Client(transport=httpx.MockTransport(g))


def _start(db, now=NOW, per_day="1"):
    social.set_opt(db, "on", "1")
    social.set_opt(db, "per_day", per_day)
    db.commit()
    return social.plan(db, now, random.Random(1))


def test_nothing_happens_until_the_founder_starts_it(db):
    assert social.run(db, NOW) == {"planned": 0, "posted": 0, "measured": 0}
    assert db.scalar(select(SocialPost.id)) is None


def test_week_plan_tamil_first_reels_and_drafts(db):
    assert _start(db) == 7
    posts = db.scalars(select(SocialPost).order_by(SocialPost.at)).all()
    assert len({to_ist(p.at).date() for p in posts}) == 7  # one a day for a week
    assert all(p.status == "draft" and p.at > NOW and p.image.startswith(b"\x89PNG") for p in posts)
    assert sum(p.lang == "ta" for p in posts) >= 4 and any(p.lang == "en" for p in posts)
    assert any(p.kind == "reel" for p in posts) and any(p.kind == "post" for p in posts)
    assert len({p.theme for p in posts}) == 7  # untried topics first, no repeats
    assert all(social.LINK in p.caption and "#BizSaathi" in p.caption for p in posts)
    assert _start(db) == 0  # already full
    assert _start(db, per_day="2") == 7  # a second slot each day
    assert social.plan(db, NOW + timedelta(days=1)) == 2  # the next day: two more at the end of the window


def test_auto_mode_plans_approved_posts(db):
    social.set_opt(db, "auto", "1")
    _start(db)
    assert {p.status for p in db.scalars(select(SocialPost))} == {"approved"}


def test_festival_greeting_before_the_festival(db):
    _start(db, now=datetime(2026, 12, 20, 3, 0, tzinfo=UTC))  # Christmas is 25 Dec
    themes = [p.theme for p in db.scalars(select(SocialPost))]
    assert themes.count("festival:christmas") == 1
    xmas = db.scalar(select(SocialPost).where(SocialPost.theme == "festival:christmas"))
    assert "Christmas" in xmas.title or "கிறிஸ்துமஸ்" in xmas.title


def test_photo_post_to_facebook_and_instagram(db, meta):
    g, client = meta
    _start(db)
    post = db.scalars(select(SocialPost).where(SocialPost.kind == "post").order_by(SocialPost.at)).first()
    assert social.publish_due(db, post.at, client) == 0  # drafts are never posted
    post.status = "approved"
    db.commit()
    assert social.publish_due(db, post.at - timedelta(minutes=1), client) == 0  # not yet
    assert social.publish_due(db, post.at, client) == 1
    db.refresh(post)
    assert post.status == "posted" and post.results["facebook"]["post_id"] and post.results["instagram"]["id"]
    fb = next(c for c in g.calls if c[1].endswith("/photos"))
    assert fb[2]["url"].endswith(f"/s/{post.token}.png") and f"tag=s{post.id}" in fb[2]["message"]
    ig = next(c for c in g.calls if c[1].endswith("/media"))
    assert "link in our bio" in ig[2]["caption"] or "bio-வில்" in ig[2]["caption"]
    assert "{link}" not in ig[2]["caption"] and "tag=s" not in ig[2]["caption"]


def test_reel_waits_until_instagram_has_processed_the_video(db, meta):
    g, client = meta
    _start(db)
    reel = db.scalars(select(SocialPost).where(SocialPost.kind == "reel").order_by(SocialPost.at)).first()
    reel.status = "approved"
    db.commit()
    assert social.publish_due(db, reel.at, client) == 0  # container made, still processing
    db.refresh(reel)
    assert reel.status == "posting" and reel.video and reel.results["facebook"]["id"].startswith("vid")
    assert "id" not in reel.results["instagram"]
    assert any(c[1].endswith("/videos") and c[2]["file_url"].endswith(".mp4") for c in g.calls)
    assert any(c[2].get("media_type") == "REELS" for c in g.calls)
    assert social.publish_due(db, reel.at + timedelta(minutes=5), client) == 1
    db.refresh(reel)
    assert reel.status == "posted" and reel.results["instagram"]["id"].startswith("igm")
    assert sum(c[1].endswith("/videos") for c in g.calls) == 1  # Facebook not posted twice


def test_paused_and_failures(db, monkeypatch, meta):
    _, client = meta
    _start(db)
    post = db.scalars(select(SocialPost).order_by(SocialPost.at)).first()
    post.status = "approved"
    social.set_opt(db, "paused", "1")
    db.commit()
    assert social.publish_due(db, post.at, client) == 0
    social.set_opt(db, "paused", "0")
    db.commit()
    down = httpx.Client(transport=httpx.MockTransport(FakeGraph(fail=True)))
    for _ in range(social.MAX_TRIES):
        social.publish_due(db, post.at, down)
    db.refresh(post)
    assert post.status == "failed" and post.tries == social.MAX_TRIES


def test_results_followers_signups_and_learning(db, meta):
    _, client = meta
    _start(db)
    posts = db.scalars(select(SocialPost).order_by(SocialPost.at)).all()
    first, second = posts[0], posts[1]
    for p in (first, second):
        p.status = "approved"
    db.commit()
    social.publish_due(db, second.at + timedelta(minutes=10), client)
    social.publish_due(db, second.at + timedelta(minutes=20), client)  # a reel's Instagram part
    later = second.at + timedelta(hours=1)
    assert social.refresh(db, later, client) == 2
    db.refresh(first)
    assert first.metrics["facebook"]["views"] == 100 and first.metrics["facebook"]["likes"] == 7
    assert first.metrics["instagram"]["views"] == 40
    assert social.engagement(first) == (140, 7 + 2 + 1 + 3 * 4)
    assert social.refresh(db, later + timedelta(hours=1), client) == 0  # every 6 hours only
    stats = {s.network: s.followers for s in db.scalars(select(SocialStat))}
    assert stats == {"facebook": 1200, "instagram": 800}
    # a shop that came from the first post's Facebook link, another from Instagram soon after the second post
    db.add(Business(owner_wa_id="919800000101", name="A", signup_source="facebook", signup_tag=f"s{first.id}",
                    first_paid_at=later, created_at=later))
    db.add(Business(owner_wa_id="919800000102", name="B", signup_source="instagram",
                    created_at=second.posted_at + timedelta(hours=3)))
    db.commit()
    joined = social.signups(db, [first, second])
    assert joined[first.id] == (1, 1) and joined[second.id] == (1, 0)
    scores = social.theme_scores(db)
    assert set(scores) == {first.theme, second.theme}
    always_best = random.Random(0)
    always_best.random = lambda: 0.99  # no exploring
    pick = social.pick_theme({t: (1, 1.0) for t in social.THEMES} | {first.theme: (1, 9999.0)}, [], always_best)
    assert pick == first.theme
    assert social.pick_theme({t: (1, 1.0) for t in social.THEMES} | {first.theme: (1, 9999.0)},
                             [first.theme], always_best) != first.theme  # not twice in a row
    s = social.summary(db, later + timedelta(days=1))
    assert s.week_posts == 2 and s.week_joined == 2 and s.followers["facebook"] == (1200, 0)
    lines = " ".join(social.weekly_lines(db, later))
    assert "shops signed up from posts" in lines and "Followers" in lines


def test_best_hours_follow_the_views(db):
    for i in range(3):
        at = datetime(2026, 12, 1 + i, 15, 0, tzinfo=UTC)  # 20:30 IST
        db.add(SocialPost(token=f"t{i}", theme="udhaar", lang="ta", kind="post", title="x", body="y", caption="z",
                          at=at, status="posted", posted_at=at, metrics_at=at,
                          metrics={"facebook": {"views": 900}}, created_at=at))
    db.commit()
    assert 20 in social.best_hours(db, 1)
    assert social.best_hours(db, 3)[:3] == sorted({20, 9, 13})


def test_founder_page_start_edit_approve_and_public_media(founder, db, web):  # noqa: F811
    page = founder.get("/admin/social")
    assert page.status_code == 200 and "Start planning posts" in page.text and "Not connected yet" in page.text
    r = founder.post("/admin/social/settings", data={"csrf": csrf_of(page.text), "per_day": "1"},
                     follow_redirects=False)
    assert r.status_code == 303
    posts = db.scalars(select(SocialPost).order_by(SocialPost.at)).all()
    assert len(posts) >= 6
    p = posts[0]
    page = founder.get("/admin/social")
    assert "Approve week" in page.text and f'/admin/social/{p.id}.png' in page.text
    assert founder.get(f"/admin/social/{p.id}.png").headers["content-type"] == "image/png"
    assert web.get(f"/s/{p.token}.png").status_code == 404  # drafts are not public
    old = p.image
    founder.post(f"/admin/social/{p.id}", data={"csrf": csrf_of(page.text), "action": "approve",
                                                "title": "New title", "body": "New words", "caption": "Hi {link}"})
    db.refresh(p)
    assert p.status == "approved" and p.title == "New title" and p.image != old
    assert web.get(f"/s/{p.token}.png").content == p.image
    assert web.get(f"/s/{p.token}.mp4").status_code == 404
    founder.post(f"/admin/social/{posts[1].id}", data={"csrf": csrf_of(page.text), "action": "skip"})
    founder.post("/admin/social/approve-week", data={"csrf": csrf_of(page.text)})
    db.expire_all()
    statuses = {q.id: q.status for q in db.scalars(select(SocialPost))}
    assert statuses[posts[1].id] == "skipped"
    assert all(st in ("approved", "skipped") for st in statuses.values())


def test_social_page_is_founder_only(web, fake_wa):  # noqa: F811
    from test_flow import OWNER

    login(web, fake_wa, OWNER)
    assert web.get("/admin/social", follow_redirects=False).status_code in (303, 403, 404)


def test_monday_report_has_social_lines(db):
    assert "Social:" in growth.weekly_text(db, NOW)


def test_landing_shows_follow_links(web, monkeypatch):  # noqa: F811
    web.cookies.clear()
    monkeypatch.setattr(get_settings(), "social_instagram_url", "https://instagram.com/bizsaathi")
    monkeypatch.setattr(get_settings(), "social_facebook_url", "javascript:alert(1)")  # not https: left out
    r = web.get("/?lang=en")
    assert "https://instagram.com/bizsaathi" in r.text and "javascript:" not in r.text
    assert "Follow BizSaathi" in r.text
