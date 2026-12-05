-- MySQL 8.0 schema for the RetailRocket known-answer cross-checks.
-- Created and populated automatically by scripts/analyze.py, also runnable by hand.
-- The analysis loop in analyze.py skips any file prefixed with "00_".

CREATE TABLE IF NOT EXISTS events (
  visitorid INT         NOT NULL,
  itemid    INT         NOT NULL,
  timestamp BIGINT      NOT NULL,
  day       INT         NOT NULL,
  event     VARCHAR(16) NOT NULL,
  KEY idx_events_visitor_day  (visitorid, day),
  KEY idx_events_visitor_item (visitorid, itemid),
  KEY idx_events_event         (event)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS first_seen (
  visitorid INT NOT NULL PRIMARY KEY,
  first_day INT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS landmark_profiles (
  visitorid                 INT         NOT NULL PRIMARY KEY,
  era                       VARCHAR(8)  NOT NULL,
  segment                   VARCHAR(24) NOT NULL,
  events_7                  INT         NOT NULL,
  return_30                 TINYINT     NOT NULL,
  purchase_next30           TINYINT     NOT NULL,
  return_no_purchase_next30 TINYINT     NOT NULL,
  inactive_7                TINYINT     NOT NULL,
  inactive_14               TINYINT     NOT NULL,
  inactive_30               TINYINT     NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS analysis_config (
  end_day INT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
