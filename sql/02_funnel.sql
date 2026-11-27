-- MySQL 8.0；沿用原项目 bank_marketing.bank_raw。
-- 分母是样本记录，不是唯一客户，不是拨打次数，也不是曝光数。
-- 仅有样本与最终认购两步；无接通或意向事件，不能推算中间步骤。
USE bank_marketing;

-- 全量两步认购转化漏斗
WITH stage AS (
 SELECT 1 AS step_no, '营销样本记录' AS step_name, COUNT(*) AS records
 FROM bank_raw
 UNION ALL
 SELECT 2, '已认购记录', SUM(CASE WHEN y='yes' THEN 1 ELSE 0 END)
 FROM bank_raw
), rates AS (
 SELECT *, FIRST_VALUE(records) OVER(ORDER BY step_no) AS entry_records,
 LAG(records) OVER(ORDER BY step_no) AS prev_records
 FROM stage
)
SELECT step_no, step_name, records,
 ROUND(records / NULLIF(entry_records,0),8) AS overall_rate,
 CASE WHEN step_no=1 THEN NULL ELSE
 ROUND(records / NULLIF(prev_records,0),8) END AS step_conversion,
 CASE WHEN step_no=1 THEN NULL ELSE prev_records-records END AS not_converted
FROM rates ORDER BY step_no;

-- 渠道分解：unknown 保留为未知，不代表一种实际获客渠道。
SELECT contact, COUNT(*) AS sample_records,
 SUM(y='yes') AS subscribed, SUM(y='no') AS not_subscribed,
 ROUND(SUM(y='yes')/NULLIF(COUNT(*),0),8) AS conversion_rate,
 ROUND(SUM(y='no')/NULLIF(COUNT(*),0),8) AS non_conversion_rate
FROM bank_raw GROUP BY contact ORDER BY sample_records DESC;

-- 本轮营销联系频次分解；campaign=1 不代表用户首次被银行联系。
WITH base AS (
 SELECT y, CASE WHEN campaign=1 THEN '01 本轮1次'
 WHEN campaign BETWEEN 2 AND 3 THEN '02 本轮2至3次'
 WHEN campaign BETWEEN 4 AND 6 THEN '03 本轮4至6次'
 ELSE '04 本轮7次及以上' END AS campaign_group
 FROM bank_raw
)
SELECT campaign_group, COUNT(*) AS sample_records,
 SUM(y='yes') AS subscribed, SUM(y='no') AS not_subscribed,
 ROUND(SUM(y='yes')/NULLIF(COUNT(*),0),8) AS conversion_rate
FROM base GROUP BY campaign_group ORDER BY campaign_group;

-- 历史成功组本次认购比例，不称为留存率或复购率。
SELECT poutcome,COUNT(*) AS sample_records,SUM(y='yes') AS subscribed,
 ROUND(SUM(y='yes')/NULLIF(COUNT(*),0),8) AS conversion_rate
FROM bank_raw GROUP BY poutcome ORDER BY sample_records DESC;

-- 职业 × 渠道：检查客户结构差异；不把渠道差异解释为渠道因果效应。
SELECT job,contact,COUNT(*) AS sample_records,SUM(y='yes') AS subscribed,
 ROUND(SUM(y='yes')/NULLIF(COUNT(*),0),8) AS conversion_rate,
 CASE WHEN COUNT(*)<100 THEN '样本不足100，谨慎解释' ELSE '' END AS sample_note
FROM bank_raw GROUP BY job,contact ORDER BY job,contact;
