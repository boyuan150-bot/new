-- Same anonymous visitor + same item, strict event order, full 7-day horizon.
WITH views AS (
 SELECT visitorid,itemid,MIN(timestamp) view_ts FROM events
 WHERE event='view' GROUP BY visitorid,itemid
 HAVING MIN(timestamp)+7*86400000 < ((SELECT end_day FROM analysis_config)+1)*86400000
), carts AS (
 SELECT e.visitorid,e.itemid,v.view_ts,MIN(e.timestamp) cart_ts
 FROM events e JOIN views v USING(visitorid,itemid)
 WHERE e.event='addtocart' AND e.timestamp>v.view_ts
 AND e.timestamp<=v.view_ts+7*86400000
 GROUP BY e.visitorid,e.itemid,v.view_ts
), buys AS (
 SELECT e.visitorid,e.itemid,MIN(e.timestamp) buy_ts
 FROM events e JOIN carts c USING(visitorid,itemid)
 WHERE e.event='transaction' AND e.timestamp>c.cart_ts
 AND e.timestamp<=c.view_ts+7*86400000
 GROUP BY e.visitorid,e.itemid
), stages AS (
 SELECT 1 step,'view_pair' stage,COUNT(*) pairs FROM views
 UNION ALL SELECT 2,'ordered_cart_pair',COUNT(*) FROM carts
 UNION ALL SELECT 3,'ordered_purchase_pair',COUNT(*) FROM buys
)
SELECT stage,pairs,1.0*pairs/FIRST_VALUE(pairs) OVER(ORDER BY step) rate_from_entry,
 1.0*pairs/LAG(pairs) OVER(ORDER BY step) rate_from_previous
FROM stages ORDER BY step;
