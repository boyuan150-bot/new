-- MySQL 8.0, executed by scripts/analyze.py. D1/D7/D30 use different eligible denominators.
WITH horizons(h) AS (SELECT 1 UNION ALL SELECT 7 UNION ALL SELECT 30),
eligible AS (
 SELECT h,f.visitorid,f.first_day FROM first_seen f CROSS JOIN horizons
 WHERE f.first_day+h <= (SELECT end_day FROM analysis_config)
), returned AS (
 SELECT DISTINCT q.h,q.visitorid FROM eligible q JOIN events e
 ON e.visitorid=q.visitorid AND e.day=q.first_day+q.h
)
SELECT q.h,COUNT(*) eligible_visitors,COUNT(r.visitorid) returned_visitors,
 1.0*COUNT(r.visitorid)/COUNT(*) retention_rate
FROM eligible q LEFT JOIN returned r ON r.h=q.h AND r.visitorid=q.visitorid
GROUP BY q.h ORDER BY q.h;
