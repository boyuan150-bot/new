-- Behaviour penetration among observed daily active visitors, not feature exposure.
SELECT DATE(FROM_UNIXTIME(day*86400)) `date`,
 COUNT(DISTINCT visitorid) active_visitors,
 COUNT(DISTINCT CASE WHEN event='addtocart' THEN visitorid END) cart_visitors,
 COUNT(DISTINCT CASE WHEN event='transaction' THEN visitorid END) purchasing_visitors,
 1.0*COUNT(DISTINCT CASE WHEN event='addtocart' THEN visitorid END)/COUNT(DISTINCT visitorid) cart_penetration,
 1.0*COUNT(DISTINCT CASE WHEN event='transaction' THEN visitorid END)/COUNT(DISTINCT visitorid) purchase_penetration
FROM events GROUP BY day ORDER BY day;
