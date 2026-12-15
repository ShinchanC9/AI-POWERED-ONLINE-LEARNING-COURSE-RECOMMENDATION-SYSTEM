"""Catalogue queries shared by several routers. All SQL uses bound parameters;
the only dynamic fragments come from fixed whitelists defined in this module."""
from __future__ import annotations

from sqlalchemy.engine import Connection

from backend.app.db import one, rows, scalar

CARD_COLUMNS = """
    c.slug, c.title, c.provider, c.difficulty, c.rating::float AS rating, c.url,
    d.name AS domain, cat.name AS category,
    coalesce(st.n_reviews, 0)::int AS n_reviews,
    round(coalesce(cs.share_positive, st.share_positive)::numeric, 4)::float AS share_positive
"""
CARD_JOINS = """
    LEFT JOIN categories cat ON cat.id = c.category_id
    LEFT JOIN categories d ON d.id = cat.parent_id
    LEFT JOIN course_review_stats st ON st.course_id = c.id
    LEFT JOIN course_sentiment cs ON cs.course_id = c.id
"""

SORTS = {
    "relevance": "rank DESC, c.rating DESC NULLS LAST, c.slug",
    "rating": "c.rating DESC NULLS LAST, n_reviews DESC, c.slug",
    "reviews": "n_reviews DESC, c.rating DESC NULLS LAST, c.slug",
    "title": "c.title, c.slug",
}
LEVELS = ("Beginner", "Intermediate", "Advanced", "Conversant")


def cards_by_slug(conn: Connection, slugs: list[str]) -> dict[str, dict]:
    if not slugs:
        return {}
    data = rows(conn, f"SELECT {CARD_COLUMNS} FROM courses c {CARD_JOINS} WHERE c.slug = ANY(:s)", s=slugs)
    return {d["slug"]: d for d in data}


def search_courses(conn: Connection, *, q: str | None, domain: str | None, category: str | None,
                   level: str | None, min_rating: float | None, sort: str, page: int, page_size: int) -> dict:
    where = ["c.is_active"]
    params: dict = {"limit": page_size, "offset": (page - 1) * page_size}
    rank = "0::float"
    if q:
        params["q"] = q
        where.append("(c.search_vector @@ websearch_to_tsquery('english', :q) OR c.title % :q)")
        rank = ("(ts_rank_cd(c.search_vector, websearch_to_tsquery('english', :q)) "
                "+ similarity(c.title, :q))::float")
    if domain:
        where.append("d.slug = :domain")
        params["domain"] = domain
    if category:
        where.append("cat.slug = :category")
        params["category"] = category
    if level:
        where.append("c.difficulty = :level")
        params["level"] = level
    if min_rating is not None:
        where.append("c.rating >= :min_rating")
        params["min_rating"] = min_rating
    order = SORTS["relevance" if sort == "relevance" and q else sort if sort != "relevance" else "rating"]
    cond = " AND ".join(where)
    total = scalar(conn, f"""SELECT count(*) FROM courses c LEFT JOIN categories cat ON cat.id = c.category_id
                             LEFT JOIN categories d ON d.id = cat.parent_id WHERE {cond}""", **params)
    items = rows(conn, f"""
        SELECT {CARD_COLUMNS}, left(c.description, 280) AS snippet, {rank} AS rank
        FROM courses c {CARD_JOINS} WHERE {cond}
        ORDER BY {order} LIMIT :limit OFFSET :offset""", **params)
    for it in items:
        it.pop("rank", None)
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def course_detail(conn: Connection, slug: str) -> dict | None:
    c = one(conn, f"""
        SELECT {CARD_COLUMNS}, c.description, c.difficulty_rank, c.rating_status, c.is_active,
               c.encoding_loss_chars > 0 AS has_encoding_loss, d.slug AS domain_slug, cat.slug AS category_slug
        FROM courses c {CARD_JOINS} WHERE c.slug = :slug""", slug=slug)
    if c is None:
        return None
    c["skills"] = [r["name"] for r in rows(conn, """
        SELECT s.name FROM course_skills k JOIN skills s ON s.id = k.skill_id
        JOIN courses c ON c.id = k.course_id WHERE c.slug = :slug ORDER BY k.position""", slug=slug)]
    c["reviews"] = review_summary(conn, slug)
    return c


def review_summary(conn: Connection, slug: str) -> dict:
    st = one(conn, """
        SELECT st.n_reviews, st.avg_stars::float AS avg_stars, st.n_1, st.n_2, st.n_3, st.n_4, st.n_5,
               st.share_positive::float AS star_share_positive, st.share_negative::float AS star_share_negative,
               round(cs.share_positive::numeric, 4)::float AS model_share_positive,
               round(cs.share_neutral::numeric, 4)::float AS model_share_neutral,
               round(cs.share_negative::numeric, 4)::float AS model_share_negative, cs.model_version
        FROM courses c JOIN course_review_stats st ON st.course_id = c.id
        LEFT JOIN course_sentiment cs ON cs.course_id = c.id
        WHERE c.slug = :slug""", slug=slug)
    if st is None:
        return {"n_reviews": 0}
    st["stars"] = {str(i): st.pop(f"n_{i}") for i in range(1, 6)}
    st["aspects"] = rows(conn, """
        SELECT a.aspect, a.mentions, a.reviews, round(a.share_positive::numeric, 4)::float AS share_positive,
               round(a.share_negative::numeric, 4)::float AS share_negative
        FROM course_aspects a JOIN courses c ON c.id = a.course_id
        JOIN ml_models m ON m.version = a.model_version AND m.is_active AND m.component = 'themes'
        WHERE c.slug = :slug ORDER BY a.mentions DESC""", slug=slug)
    return st


def course_reviews(conn: Connection, slug: str, *, sentiment: str | None, page: int, page_size: int) -> dict:
    params = {"slug": slug, "limit": page_size, "offset": (page - 1) * page_size}
    cond = ""
    if sentiment:
        cond = "AND coalesce(s.label, r.star_sentiment) = :sentiment"
        params["sentiment"] = sentiment
    base = f"""
        FROM reviews r JOIN courses c ON c.id = r.course_id
        LEFT JOIN (SELECT s.review_key, s.label, greatest(s.p_negative, s.p_neutral, s.p_positive) AS confidence
                   FROM review_sentiment s JOIN ml_models m ON m.version = s.model_version
                   AND m.is_active AND m.component = 'sentiment') s ON s.review_key = r.review_key
        WHERE c.slug = :slug {cond}"""
    total = scalar(conn, f"SELECT count(*) {base}", **params)
    items = rows(conn, f"""
        SELECT r.review_key AS id, r.text, r.rating, r.language, r.star_sentiment,
               s.label AS model_sentiment, round(s.confidence::numeric, 3)::float AS confidence
        {base} ORDER BY r.char_len DESC, r.review_key LIMIT :limit OFFSET :offset""", **params)
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def categories(conn: Connection) -> list[dict]:
    data = rows(conn, """
        SELECT d.slug AS domain_slug, d.name AS domain_name, k.slug, k.name,
               count(c.id) FILTER (WHERE c.is_active)::int AS courses
        FROM categories d JOIN categories k ON k.parent_id = d.id
        LEFT JOIN courses c ON c.category_id = k.id
        WHERE d.parent_id IS NULL
        GROUP BY d.slug, d.name, k.slug, k.name ORDER BY d.name, k.name""")
    out: dict[str, dict] = {}
    for r in data:
        dom = out.setdefault(r["domain_slug"], {"slug": r["domain_slug"], "name": r["domain_name"],
                                                "courses": 0, "categories": []})
        dom["courses"] += r["courses"]
        dom["categories"].append({"slug": r["slug"], "name": r["name"], "courses": r["courses"]})
    return list(out.values())
