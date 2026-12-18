-- P5 analytics in HiveQL, executed by HiveServer2 on Tez over the Spark curated tables.
--   beeline ... --hivevar run=<spark_run_id> -f analytics.hql      (see bigdata/scripts/analytics.sh)
-- Every result is an external Parquet table under /coursedb/analytics/<run>/, so Spark can read
-- it (Hive 4 managed tables are transactional, which Spark cannot read) and so each run's
-- output stays in its own folder.
SET hive.execution.engine=tez;
SET hive.compute.query.using.stats=false;
CREATE DATABASE IF NOT EXISTS analytics LOCATION '/coursedb/analytics/_db';

-- Review sentiment per domain: star-derived sentiment against the fine-tuned model's labels.
DROP TABLE IF EXISTS analytics.domain_sentiment;
CREATE EXTERNAL TABLE analytics.domain_sentiment STORED AS PARQUET
LOCATION '/coursedb/analytics/${hivevar:run}/domain_sentiment'
TBLPROPERTIES ('run_id'='${hivevar:run}') AS
WITH c AS (
  SELECT c.slug, c.domain AS domain_slug, k.name AS domain
  FROM coursedb.courses c
  LEFT JOIN coursedb.categories k ON k.slug = c.domain AND k.parent_slug IS NULL),
r AS (
  SELECT r.course_slug, r.rating, r.star_sentiment, p.label AS model_label
  FROM coursedb.reviews r
  LEFT JOIN reference.sentiment_review_predictions p ON p.review_key = r.review_key
  WHERE r.course_slug IS NOT NULL)
SELECT c.domain_slug, c.domain,
       COUNT(DISTINCT c.slug)                                              AS courses,
       COUNT(DISTINCT r.course_slug)                                       AS courses_with_reviews,
       COUNT(r.rating)                                                     AS reviews,
       ROUND(AVG(r.rating), 3)                                             AS avg_stars,
       ROUND(AVG(CASE WHEN r.rating IS NULL THEN NULL
                      WHEN r.star_sentiment = 'positive' THEN 1.0 ELSE 0.0 END), 4) AS star_positive_share,
       ROUND(AVG(CASE WHEN r.model_label IS NULL THEN NULL
                      WHEN r.model_label = 'positive' THEN 1.0 ELSE 0.0 END), 4)    AS model_positive_share,
       ROUND(AVG(CASE WHEN r.model_label IS NULL THEN NULL
                      WHEN r.model_label = r.star_sentiment THEN 1.0 ELSE 0.0 END), 4) AS label_agreement
FROM c LEFT JOIN r ON r.course_slug = c.slug
GROUP BY c.domain_slug, c.domain;

-- Providers: catalogue size, course ratings and review volume.
DROP TABLE IF EXISTS analytics.provider_summary;
CREATE EXTERNAL TABLE analytics.provider_summary STORED AS PARQUET
LOCATION '/coursedb/analytics/${hivevar:run}/provider_summary'
TBLPROPERTIES ('run_id'='${hivevar:run}') AS
WITH s AS (
  SELECT course_slug, COUNT(*) AS n, SUM(rating) AS stars,
         SUM(CASE WHEN star_sentiment = 'positive' THEN 1 ELSE 0 END) AS pos
  FROM coursedb.reviews WHERE course_slug IS NOT NULL GROUP BY course_slug)
SELECT c.provider,
       COUNT(*)                                   AS courses,
       COUNT(c.rating)                            AS rated_courses,
       ROUND(AVG(c.rating), 2)                    AS avg_course_rating,
       COUNT(DISTINCT c.domain)                   AS domains,
       COUNT(s.course_slug)                       AS courses_with_reviews,
       COALESCE(SUM(s.n), 0)                      AS reviews,
       ROUND(SUM(s.stars) / SUM(s.n), 3)          AS avg_stars,
       ROUND(SUM(s.pos) / SUM(s.n), 4)            AS star_positive_share
FROM coursedb.courses c LEFT JOIN s ON s.course_slug = c.slug
GROUP BY c.provider;

-- Skills: how widely each skill is taught, and how those courses are rated.
-- Display name: the most frequent spelling of the skill (ties: alphabetical).
DROP TABLE IF EXISTS analytics.skill_summary;
CREATE EXTERNAL TABLE analytics.skill_summary STORED AS PARQUET
LOCATION '/coursedb/analytics/${hivevar:run}/skill_summary'
TBLPROPERTIES ('run_id'='${hivevar:run}') AS
WITH spelled AS (
  SELECT skill_key, skill,
         ROW_NUMBER() OVER (PARTITION BY skill_key ORDER BY n DESC, skill) AS rn
  FROM (SELECT skill_key, skill, COUNT(*) AS n FROM coursedb.course_skills GROUP BY skill_key, skill) t),
s AS (SELECT course_slug, COUNT(*) AS n FROM coursedb.reviews WHERE course_slug IS NOT NULL GROUP BY course_slug)
SELECT k.skill_key, n.skill,
       COUNT(DISTINCT k.slug)          AS courses,
       COUNT(DISTINCT c.domain)        AS domains,
       COUNT(DISTINCT c.provider)      AS providers,
       ROUND(AVG(c.rating), 2)         AS avg_course_rating,
       COALESCE(SUM(s.n), 0)           AS reviews
FROM coursedb.course_skills k
JOIN coursedb.courses c ON c.slug = k.slug
JOIN spelled n ON n.skill_key = k.skill_key AND n.rn = 1
LEFT JOIN s ON s.course_slug = k.slug
GROUP BY k.skill_key, n.skill;

-- Domain x difficulty: where the catalogue is thin, and how ratings vary with level.
DROP TABLE IF EXISTS analytics.domain_difficulty;
CREATE EXTERNAL TABLE analytics.domain_difficulty STORED AS PARQUET
LOCATION '/coursedb/analytics/${hivevar:run}/domain_difficulty'
TBLPROPERTIES ('run_id'='${hivevar:run}') AS
SELECT c.domain AS domain_slug, k.name AS domain, c.difficulty, c.difficulty_rank,
       COUNT(*)                    AS courses,
       COUNT(c.rating)             AS rated_courses,
       ROUND(AVG(c.rating), 2)     AS avg_course_rating
FROM coursedb.courses c
LEFT JOIN coursedb.categories k ON k.slug = c.domain AND k.parent_slug IS NULL
GROUP BY c.domain, k.name, c.difficulty, c.difficulty_rank;

-- Review text by star rating (all reviews, linked or not). PERCENTILE is exact for integers.
DROP TABLE IF EXISTS analytics.review_length_by_star;
CREATE EXTERNAL TABLE analytics.review_length_by_star STORED AS PARQUET
LOCATION '/coursedb/analytics/${hivevar:run}/review_length_by_star'
TBLPROPERTIES ('run_id'='${hivevar:run}') AS
SELECT CAST(rating AS INT)                                        AS stars,
       COUNT(*)                                                   AS reviews,
       ROUND(AVG(char_len), 1)                                    AS avg_chars,
       PERCENTILE(CAST(char_len AS BIGINT), 0.5)                  AS median_chars,
       ROUND(AVG(CASE WHEN is_short THEN 1.0 ELSE 0.0 END), 4)    AS short_share,
       ROUND(AVG(CASE WHEN language = 'en' THEN 1.0 ELSE 0.0 END), 4) AS english_share,
       ROUND(AVG(CASE WHEN is_label_conflict THEN 1.0 ELSE 0.0 END), 4) AS label_conflict_share
FROM coursedb.reviews
GROUP BY rating;
