-- SQLite, executed by scripts/analyze.py. D1/D7/D30 use different eligible denominators.
WITH horizons(h) AS (VALUES(1),(7),(30)),
eligible AS (
 SELECT h,f.visitorid,f.first_day FROM first_seen f CROSS JOIN horizons
 WHERE f.first_day+h <= (SELECT end_day FROM analysis_config)
), returned AS (
 SELECT DISTINCT q.h,q.visitorid FROM eligible q JOIN events e
 ON e.visitorid=q.visitorid AND e.day=q.first_day+q.h
)
SELECT q.h,COUNT(*) eligible_visitors,COUNT(r.visitorid) returned_visitors,
 1.0*COUNT(r.visitorid)/COUNT(*) retention_rate
FROM eligible q LEFT JOIN returned r USING(h,visitorid)
GROUP BY q.h ORDER BY q.h;
