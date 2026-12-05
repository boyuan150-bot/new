-- Segment uses only first observed days 0-6; outcomes use days 7-36.
SELECT era,segment,COUNT(*) visitors,AVG(events_7) avg_events_first7,
 AVG(return_30) return_next30,AVG(purchase_next30) purchase_next30,
 AVG(return_no_purchase_next30) return_no_purchase_next30,
 AVG(inactive_7) inactive_next7,AVG(inactive_14) inactive_next14,
 AVG(inactive_30) inactive_next30
FROM landmark_profiles GROUP BY era,segment ORDER BY era,segment;
