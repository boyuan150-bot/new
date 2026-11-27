
/* =========================================================
   客户营销转化分析与精细化运营策略
   数据库: bank_marketing
   原始表: bank_raw
   说明: Navicat 中 default 字段映射为 default_status
   ========================================================= */

USE bank_marketing;

-- 01 数据规模与目标变量
SELECT COUNT(*) AS total_rows,
       SUM(y='yes') AS subscribed,
       SUM(y='no') AS not_subscribed,
       ROUND(100.0*SUM(y='yes')/COUNT(*),2) AS conversion_rate_pct
FROM bank_raw;

-- 02 NULL 与重复检查
SELECT
  SUM(age IS NULL) AS age_null,
  SUM(job IS NULL) AS job_null,
  SUM(marital IS NULL) AS marital_null,
  SUM(education IS NULL) AS education_null,
  SUM(default_status IS NULL) AS default_null,
  SUM(balance IS NULL) AS balance_null,
  SUM(housing IS NULL) AS housing_null,
  SUM(loan IS NULL) AS loan_null,
  SUM(contact IS NULL) AS contact_null,
  SUM(duration IS NULL) AS duration_null,
  SUM(campaign IS NULL) AS campaign_null,
  SUM(pdays IS NULL) AS pdays_null,
  SUM(previous IS NULL) AS previous_null,
  SUM(poutcome IS NULL) AS poutcome_null,
  SUM(y IS NULL) AS y_null
FROM bank_raw;

SELECT COUNT(*) AS duplicate_rows
FROM (
  SELECT age,job,marital,education,default_status,balance,housing,loan,
         contact,day,month,duration,campaign,pdays,previous,poutcome,y,
         COUNT(*) AS n
  FROM bank_raw
  GROUP BY age,job,marital,education,default_status,balance,housing,loan,
           contact,day,month,duration,campaign,pdays,previous,poutcome,y
  HAVING COUNT(*) > 1
) d;

-- 03 分类字段 unknown 检查（unknown 是数据状态，不直接删除）
SELECT 'job' AS field_name, COUNT(*) AS unknown_count FROM bank_raw WHERE job='unknown'
UNION ALL SELECT 'education', COUNT(*) FROM bank_raw WHERE education='unknown'
UNION ALL SELECT 'contact', COUNT(*) FROM bank_raw WHERE contact='unknown'
UNION ALL SELECT 'poutcome', COUNT(*) FROM bank_raw WHERE poutcome='unknown';

-- 04 数值字段范围与特殊编码检查
SELECT
 MIN(age) AS age_min, MAX(age) AS age_max,
 MIN(balance) AS balance_min, MAX(balance) AS balance_max,
 MIN(duration) AS duration_min, MAX(duration) AS duration_max,
 MIN(campaign) AS campaign_min, MAX(campaign) AS campaign_max,
 MIN(pdays) AS pdays_min, MAX(pdays) AS pdays_max,
 MIN(previous) AS previous_min, MAX(previous) AS previous_max
FROM bank_raw;

SELECT
 SUM(balance < 0) AS negative_balance_rows,
 SUM(duration = 0) AS zero_duration_rows,
 SUM(duration > 1800) AS duration_over_30min_rows,
 SUM(campaign > 10) AS campaign_over_10_rows,
 SUM(pdays = -1) AS pdays_minus_1_rows
FROM bank_raw;

-- 05 客户画像
SELECT job, COUNT(*) AS customer_count,
       SUM(y='yes') AS subscribed,
       ROUND(100.0*SUM(y='yes')/COUNT(*),2) AS conversion_rate_pct
FROM bank_raw GROUP BY job ORDER BY conversion_rate_pct DESC;

SELECT marital, COUNT(*) AS customer_count,
       SUM(y='yes') AS subscribed,
       ROUND(100.0*SUM(y='yes')/COUNT(*),2) AS conversion_rate_pct
FROM bank_raw GROUP BY marital ORDER BY conversion_rate_pct DESC;

SELECT education, COUNT(*) AS customer_count,
       SUM(y='yes') AS subscribed,
       ROUND(100.0*SUM(y='yes')/COUNT(*),2) AS conversion_rate_pct
FROM bank_raw GROUP BY education ORDER BY conversion_rate_pct DESC;

-- 06 资产与贷款情况
SELECT
 CASE WHEN balance < 0 THEN '1.负余额'
      WHEN balance < 500 THEN '2.0-499'
      WHEN balance < 2000 THEN '3.500-1999'
      WHEN balance < 5000 THEN '4.2000-4999'
      ELSE '5.5000及以上' END AS balance_group,
 COUNT(*) AS customer_count, SUM(y='yes') AS subscribed,
 ROUND(100.0*SUM(y='yes')/COUNT(*),2) AS conversion_rate_pct
FROM bank_raw GROUP BY balance_group ORDER BY balance_group;

SELECT housing, loan, COUNT(*) AS customer_count,
       SUM(y='yes') AS subscribed,
       ROUND(100.0*SUM(y='yes')/COUNT(*),2) AS conversion_rate_pct
FROM bank_raw GROUP BY housing, loan ORDER BY housing, loan;

-- 07 营销渠道与月份
SELECT contact, COUNT(*) AS customer_count,
       SUM(y='yes') AS subscribed,
       ROUND(100.0*SUM(y='yes')/COUNT(*),2) AS conversion_rate_pct
FROM bank_raw GROUP BY contact ORDER BY conversion_rate_pct DESC;

SELECT month, COUNT(*) AS customer_count,
       SUM(y='yes') AS subscribed,
       ROUND(100.0*SUM(y='yes')/COUNT(*),2) AS conversion_rate_pct
FROM bank_raw GROUP BY month
ORDER BY FIELD(month,'jan','feb','mar','apr','may','jun','jul','aug','sep','oct','nov','dec');

-- 08 当前活动触达次数分组
SELECT
 CASE WHEN campaign=1 THEN '1.本轮联系1次'
      WHEN campaign BETWEEN 2 AND 3 THEN '2.低频触达'
      WHEN campaign BETWEEN 4 AND 6 THEN '3.中频触达'
      ELSE '4.高频触达' END AS campaign_group,
 COUNT(*) AS customer_count, SUM(y='yes') AS subscribed,
 ROUND(100.0*SUM(y='yes')/COUNT(*),2) AS conversion_rate_pct
FROM bank_raw GROUP BY campaign_group ORDER BY campaign_group;

-- 09 历史营销结果
SELECT poutcome, COUNT(*) AS customer_count,
       SUM(y='yes') AS subscribed,
       ROUND(100.0*SUM(y='yes')/COUNT(*),2) AS conversion_rate_pct
FROM bank_raw GROUP BY poutcome ORDER BY conversion_rate_pct DESC;

-- 10 历史联系次数分组
SELECT
 CASE WHEN previous=0 THEN '1.从未历史联系'
      WHEN previous BETWEEN 1 AND 3 THEN '2.低频历史联系'
      WHEN previous BETWEEN 4 AND 6 THEN '3.中频历史联系'
      ELSE '4.高频历史联系' END AS previous_group,
 COUNT(*) AS customer_count, SUM(y='yes') AS subscribed,
 ROUND(100.0*SUM(y='yes')/COUNT(*),2) AS conversion_rate_pct
FROM bank_raw GROUP BY previous_group ORDER BY previous_group;

-- 11 年龄分组
SELECT
 CASE WHEN age <= 25 THEN '1.25岁及以下'
      WHEN age <= 35 THEN '2.26-35岁'
      WHEN age <= 45 THEN '3.36-45岁'
      WHEN age <= 55 THEN '4.46-55岁'
      WHEN age <= 65 THEN '5.56-65岁'
      ELSE '6.65岁以上' END AS age_group,
 COUNT(*) AS customer_count, SUM(y='yes') AS subscribed,
 ROUND(100.0*SUM(y='yes')/COUNT(*),2) AS conversion_rate_pct
FROM bank_raw GROUP BY age_group ORDER BY age_group;

-- 12 职业 × 渠道交叉分析
SELECT job, contact, COUNT(*) AS customer_count,
       SUM(y='yes') AS subscribed,
       ROUND(100.0*SUM(y='yes')/COUNT(*),2) AS conversion_rate_pct
FROM bank_raw GROUP BY job, contact
ORDER BY job, conversion_rate_pct DESC;

-- 13 职业 × 当前活动触达频次
SELECT job,
 CASE WHEN campaign=1 THEN '本轮联系1次'
      WHEN campaign BETWEEN 2 AND 3 THEN '低频触达'
      WHEN campaign BETWEEN 4 AND 6 THEN '中频触达'
      ELSE '高频触达' END AS campaign_group,
 COUNT(*) AS customer_count, SUM(y='yes') AS subscribed,
 ROUND(100.0*SUM(y='yes')/COUNT(*),2) AS conversion_rate_pct
FROM bank_raw GROUP BY job, campaign_group
ORDER BY job, campaign_group;

-- 14 duration 仅作事后描述性分析，不用于营销前预测
SELECT
 CASE WHEN duration < 120 THEN '短通话(<2分钟)'
      WHEN duration < 300 THEN '中等通话(2-5分钟)'
      ELSE '较长通话(5分钟及以上)' END AS duration_group,
 COUNT(*) AS customer_count, SUM(y='yes') AS subscribed,
 ROUND(100.0*SUM(y='yes')/COUNT(*),2) AS conversion_rate_pct
FROM bank_raw GROUP BY duration_group ORDER BY duration_group;

/* 重要口径：
   campaign = 本轮营销活动联系次数；
   previous = 之前营销活动的联系次数；
   pdays = 距离上次历史联系的天数，-1 表示之前没有联系；
   duration = 本次通话时长，通话结束后才知道，存在目标泄漏风险，
              不可用于营销前预测模型。
*/
