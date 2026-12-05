"""Reproducible RetailRocket analysis. UTC; first-observed, not registration cohorts.

Run from any directory: python scripts/analyze.py
"""
from pathlib import Path
import hashlib
import json
import os
import sys
import time

import pymysql

import numpy as np
import pandas as pd
from scipy.stats import norm
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'results'
ASSETS = ROOT / 'assets'
DAY = 86400000
SEED = 20261204

MYSQL_DB = os.environ.get('MYSQL_DATABASE', 'retailrocket')
MYSQL_HOST = os.environ.get('MYSQL_HOST', '127.0.0.1')
MYSQL_PORT = int(os.environ.get('MYSQL_PORT', '3306'))
MYSQL_USER = os.environ.get('MYSQL_USER', 'root')
MYSQL_PASSWORD = os.environ.get('MYSQL_PASSWORD', '')


def _mysql_connect(database=None):
    return pymysql.connect(host=MYSQL_HOST, port=MYSQL_PORT, user=MYSQL_USER,
                           password=MYSQL_PASSWORD, database=database,
                           charset='utf8mb4', autocommit=True)


def _mysql_bulk(cur, table, df, cols, chunksize=50000):
    """Bulk-load via explicit multi-row INSERT (fast; avoids per-row round trips)."""
    arr = df[cols].to_numpy()
    row_ph = '(' + ','.join(['%s'] * len(cols)) + ')'
    prefix = f"INSERT INTO {table} ({','.join(cols)}) VALUES "
    for i in range(0, len(arr), chunksize):
        chunk = arr[i:i + chunksize]
        cur.execute(prefix + ','.join([row_ph] * len(chunk)), chunk.ravel().tolist())


def _mysql_query(cur, sql):
    cur.execute(sql)
    cols = [d[0] for d in cur.description]
    return pd.DataFrame(cur.fetchall(), columns=cols)


def save(frame, name):
    frame.to_csv(OUT / (name + '.csv'), index=False, encoding='utf-8-sig')
    return frame


def wilson(successes, n):
    if n == 0:
        return (np.nan, np.nan)
    z = norm.ppf(.975)
    p = successes / n
    center = (p + z*z/(2*n))/(1+z*z/n)
    half = z*np.sqrt(p*(1-p)/n+z*z/(4*n*n))/(1+z*z/n)
    return center-half, center+half


def ordered_item_funnel(events, complete_end_day, window=7):
    """Strictly ordered, same visitor AND item; all pairs have a full 7x24h window.

    End day is the last fully observed UTC date, inclusive. Tied timestamps do
    not establish temporal order. Purchase without a cart is not forced into it.
    """
    keys = ['visitorid', 'itemid']
    views = events[events.event.eq('view')].groupby(keys, as_index=False).timestamp.min()
    views = views.rename(columns={'timestamp': 'view_ts'})
    views = views[views.view_ts + window*DAY < (complete_end_day+1)*DAY].copy()
    carts = events.loc[events.event.eq('addtocart'), keys+['timestamp']].merge(views, on=keys)
    carts = carts[(carts.timestamp > carts.view_ts) & (carts.timestamp <= carts.view_ts+window*DAY)]
    carts = carts.groupby(keys, as_index=False).agg(cart_ts=('timestamp', 'min'), view_ts=('view_ts', 'first'))
    buys = events.loc[events.event.eq('transaction'), keys+['timestamp']].merge(carts, on=keys)
    buys = buys[(buys.timestamp > buys.cart_ts) & (buys.timestamp <= buys.view_ts+window*DAY)]
    n_buy = len(buys[keys].drop_duplicates())
    n = [len(views), len(carts), n_buy]
    return pd.DataFrame({'stage': ['view_pair', 'ordered_cart_pair', 'ordered_purchase_pair'],
                         'pairs': n, 'rate_from_entry': np.array(n)/max(n[0], 1),
                         'rate_from_previous': [np.nan, n[1]/max(n[0], 1), n[2]/max(n[1], 1)]})


def retention_table(user_days, users, end_day, horizons=(1, 7, 30)):
    """Exact-day return; censor each denominator at its own horizon."""
    activity = user_days.merge(users[['visitorid', 'first_day']], on='visitorid')
    activity['age'] = activity.day-activity.first_day
    rows = []
    for h in horizons:
        eligible = users[users.first_day+h <= end_day]
        returned = activity[(activity.age == h) & (activity.day <= end_day)]
        n, s = len(eligible), returned.visitorid.nunique()
        lo, hi = wilson(s, n)
        rows.append({'horizon_days': h, 'eligible_visitors': n, 'returned_visitors': s,
                     'retention_rate': s/n if n else np.nan, 'ci_low': lo, 'ci_high': hi})
    return pd.DataFrame(rows), activity


def week_number(day):
    # Unix epoch is Thursday; Monday-aligned integer week.
    return (day+3)//7


def segment_name(f):
    return np.select([f.purchases_7.gt(0), f.carts_7.gt(0),
                      f.active_days_7.ge(2) | f.views_7.ge(5)],
                     ['purchased', 'cart_no_purchase', 'engaged_browse'],
                     default='light_browse')


def profile_summaries(features, era=None):
    dims = ['segment'] if era is None else ['era', 'segment']
    p = features.groupby(dims).agg(
        visitors=('visitorid', 'size'), avg_events_7=('events_7', 'mean'),
        avg_active_days_7=('active_days_7', 'mean'),
        returns_30=('return_30', 'sum'), purchases_next30=('purchase_next30', 'sum'),
        return_no_purchase_next30=('return_no_purchase_next30', 'sum'),
        inactive_7=('inactive_7', 'sum'), inactive_14=('inactive_14', 'sum'),
        inactive_30=('inactive_30', 'sum')).reset_index()
    for k in ['returns_30', 'purchases_next30', 'return_no_purchase_next30',
              'inactive_7', 'inactive_14', 'inactive_30']:
        p[k+'_rate'] = p[k]/p.visitors
    ci = [wilson(r.returns_30, r.visitors) for r in p.itertuples()]
    p['return30_ci_low'] = [c[0] for c in ci]
    p['return30_ci_high'] = [c[1] for c in ci]
    return p


def _cart_prep(features):
    """Non-buyers with a cart indicator and the covariate bins used for stratification."""
    f = features[features.purchases_7.eq(0)].copy()
    f['cart_user'] = f.carts_7.gt(0).astype(int)
    f['active_bin'] = pd.cut(f.active_days_7, [0,1,2,7], labels=['1','2','3-7'])
    f['view_bin'] = pd.cut(f.views_7, [-1,1,4,9,np.inf], labels=['0-1','2-4','5-9','10+'])
    return f


def _strata_agg(g):
    """Aggregate visitors, returns and purchases per era x covariate stratum x cart group."""
    return g.groupby(['era','active_bin','view_bin','cart_user'], observed=True).agg(
        n=('return_30','size'), y_ret=('return_30','sum'),
        y_buy=('purchase_next30','sum')).reset_index()


def _standardized_estimate(strata):
    """Crude and direct-standardized rates from an aggregated strata table.

    Direct standardization weights each common-support stratum (>=30 visitors in
    both cart groups) by its total (cart+no-cart) visitor count within the era.
    Point estimates only; uncertainty comes from the visitor-level bootstrap.
    """
    rows = []
    for era, s in strata.groupby('era'):
        n = s.pivot_table(index=['active_bin','view_bin'], columns='cart_user',
                          values='n', observed=True).reindex(columns=[0,1]).fillna(0)
        support = n[(n[0]>=30)&(n[1]>=30)]
        total = float(support.sum().sum())
        weights = support.sum(axis=1)/total if total else support.sum(axis=1)
        no_cart = s[s.cart_user.eq(0)]
        cart = s[s.cart_user.eq(1)]
        n0, n1 = int(no_cart.n.sum()), int(cart.n.sum())
        for outcome, ycol in [('return30','y_ret'), ('purchase30','y_buy')]:
            y = s.pivot_table(index=['active_bin','view_bin'], columns='cart_user',
                              values=ycol, observed=True).reindex(columns=[0,1]).fillna(0)
            crude0 = float(no_cart[ycol].sum()/n0) if n0 else np.nan
            crude1 = float(cart[ycol].sum()/n1) if n1 else np.nan
            if len(support):
                rates = y.reindex(support.index)/support
                std0 = float((weights*rates[0]).sum())
                std1 = float((weights*rates[1]).sum())
            else:
                std0 = std1 = np.nan
            rows.append({'era': era, 'outcome': outcome,
                         'no_cart_visitors': n0, 'cart_visitors': n1,
                         'crude_no_cart': crude0, 'crude_cart': crude1,
                         'standardized_no_cart': std0, 'standardized_cart': std1,
                         'common_support_strata': int(len(support)),
                         'common_support_visitors': int(total),
                         'support_fraction': total/(n0+n1) if (n0+n1) else np.nan})
    return pd.DataFrame(rows)


def _std_from_mat(eras, era_cell, nmat, ymat_ret, ymat_buy):
    """Standardized gap and RR per era x outcome from numpy stratum-count matrices."""
    rows = []
    for e_i, era in enumerate(eras):
        cells = np.where(era_cell == e_i)[0]
        n0 = nmat[cells, 0]
        n1 = nmat[cells, 1]
        support = (n0 >= 30) & (n1 >= 30)
        tot = float((n0[support] + n1[support]).sum())
        if tot == 0:
            for outcome in ['return30', 'purchase30']:
                rows.append((era, outcome, np.nan, np.nan))
            continue
        w = (n0[support] + n1[support]) / tot
        for outcome, ymat in [('return30', ymat_ret), ('purchase30', ymat_buy)]:
            y0 = ymat[cells, 0][support]
            y1 = ymat[cells, 1][support]
            std0 = float((w * y0 / n0[support]).sum())
            std1 = float((w * y1 / n1[support]).sum())
            rows.append((era, outcome, std1 - std0, std1 / std0 if std0 != 0 else np.nan))
    return rows


def _bootstrap_standardized(g, n_bootstrap, seed):
    """Vectorized visitor-level bootstrap of the standardized gap and RR.

    Encodes each visitor as a stratum id, resamples ids, and re-aggregates with
    numpy bincount (far faster than per-replicate pandas groupby on ~1M rows).
    """
    ret = g.return_30.to_numpy(dtype=float)
    buy = g.purchase_next30.to_numpy(dtype=float)
    codes, strata_uniques = pd.factorize(list(zip(g.era, g.active_bin, g.view_bin, g.cart_user)), sort=False)
    cell_codes, cell_uniques = pd.factorize(list(zip(g.era, g.active_bin, g.view_bin)), sort=False)
    K = len(strata_uniques)
    C = len(cell_uniques)
    cell_lookup = {t: i for i, t in enumerate(cell_uniques)}
    cell_s = np.array([cell_lookup[(u[0], u[1], u[2])] for u in strata_uniques], dtype=np.int64)
    cart_s = np.array([u[3] for u in strata_uniques], dtype=np.int64)
    cc = cell_s * 2 + cart_s
    eras = sorted(set(u[0] for u in cell_uniques))
    era_index = {e: i for i, e in enumerate(eras)}
    era_cell = np.array([era_index[u[0]] for u in cell_uniques], dtype=np.int64)
    n = len(g)
    rng = np.random.default_rng(seed)
    rows = []
    for _ in range(n_bootstrap):
        idx = rng.integers(0, n, n)
        cnt = np.bincount(codes[idx], minlength=K).astype(float)
        yret = np.bincount(codes[idx], weights=ret[idx], minlength=K)
        ybuy = np.bincount(codes[idx], weights=buy[idx], minlength=K)
        nmat = np.bincount(cc, weights=cnt, minlength=2 * C).reshape(C, 2)
        ymat_ret = np.bincount(cc, weights=yret, minlength=2 * C).reshape(C, 2)
        ymat_buy = np.bincount(cc, weights=ybuy, minlength=2 * C).reshape(C, 2)
        rows.extend(_std_from_mat(eras, era_cell, nmat, ymat_ret, ymat_buy))
    return pd.DataFrame(rows, columns=['era', 'outcome', 'standardized_gap', 'standardized_rr'])


def covariate_balance(features):
    """Standardized mean difference (SMD) of first-week covariates, crude vs standardized.

    Crude SMD compares cart and no-cart users overall; standardized SMD reweights each
    stratum by its common-support size, mirroring the direct standardization. Because the
    strata are defined on active days and view volume, their standardized SMD collapses by
    construction; event volume is not in the strata and retains residual imbalance.
    """
    f = _cart_prep(features)
    rows = []
    for era, sub in f.groupby('era'):
        for cov in ['active_days_7','views_7','events_7']:
            x0 = sub.loc[sub.cart_user.eq(0), cov].astype(float)
            x1 = sub.loc[sub.cart_user.eq(1), cov].astype(float)
            denom = len(x0)+len(x1)-2
            pooled = np.sqrt(((len(x0)-1)*x0.var()+(len(x1)-1)*x1.var())/denom) if denom > 0 else np.nan
            crude_smd = (x1.mean()-x0.mean())/pooled if pd.notna(pooled) and pooled > 0 else np.nan
            n = sub.groupby(['active_bin','view_bin','cart_user'], observed=True)[cov].size().reset_index(name='n')
            m = sub.groupby(['active_bin','view_bin','cart_user'], observed=True)[cov].mean().reset_index()
            mm = m.merge(n, on=['active_bin','view_bin','cart_user'])
            piv_n = mm.pivot_table(index=['active_bin','view_bin'], columns='cart_user',
                                   values='n', observed=True).reindex(columns=[0,1]).fillna(0)
            support = piv_n[(piv_n[0]>=30)&(piv_n[1]>=30)]
            total = float(support.sum().sum())
            weights = support.sum(axis=1)/total if total else support.sum(axis=1)
            piv_m = mm.pivot_table(index=['active_bin','view_bin'], columns='cart_user',
                                   values=cov, observed=True).reindex(support.index)
            std0 = float((weights*piv_m[0]).sum()) if len(support) else np.nan
            std1 = float((weights*piv_m[1]).sum()) if len(support) else np.nan
            rows.append({'era': era, 'covariate': cov,
                         'cart_mean': float(x1.mean()), 'no_cart_mean': float(x0.mean()),
                         'pooled_sd': float(pooled) if pd.notna(pooled) else np.nan,
                         'crude_smd': float(crude_smd) if pd.notna(crude_smd) else np.nan,
                         'standardized_cart_mean': std1, 'standardized_no_cart_mean': std0,
                         'standardized_smd': (std1-std0)/pooled if pd.notna(pooled) and pooled > 0 else np.nan})
    return pd.DataFrame(rows)


def balanced_comparison(features, n_bootstrap=1000, seed=SEED):
    """Cart vs no-cart association with visitor-level bootstrap confidence intervals.

    Excludes first-week buyers; common support requires >=30 visitors in each cart
    group per stratum. Direct standardization removes only the listed covariate
    imbalance (active days and view volume), so the standardized gap is a covariate-
    adjusted association, not a causal treatment effect.
    """
    f = _cart_prep(features)
    g = f[['era','active_bin','view_bin','cart_user','return_30','purchase_next30']]
    strata = _strata_agg(g)
    save(strata.rename(columns={'n':'visitors','y_ret':'returned','y_buy':'bought'}),
         'cart_association_strata')
    point = _standardized_estimate(strata)
    point['crude_gap'] = point.crude_cart - point.crude_no_cart
    point['standardized_gap'] = point.standardized_cart - point.standardized_no_cart
    point['crude_rr'] = point.crude_cart / point.crude_no_cart
    point['standardized_rr'] = point.standardized_cart / point.standardized_no_cart
    boot = _bootstrap_standardized(g, n_bootstrap, seed)
    for stat in ['standardized_gap','standardized_rr']:
        lo = boot.groupby(['era','outcome'])[stat].quantile(.025).rename(stat+'_ci_low')
        hi = boot.groupby(['era','outcome'])[stat].quantile(.975).rename(stat+'_ci_high')
        point = point.merge(lo.reset_index(), on=['era','outcome'])
        point = point.merge(hi.reset_index(), on=['era','outcome'])
    return point


def main():
    start = time.time()
    OUT.mkdir(exist_ok=True)
    ASSETS.mkdir(exist_ok=True)
    raw_path = ROOT / 'data/raw/events.csv'
    raw = pd.read_csv(raw_path, dtype={'timestamp':'int64','visitorid':'int32',
                                     'event':'category','itemid':'int32'})
    expected_types = ['view','addtocart','transaction']  # list, not set: deterministic column order below
    assert set(raw.event.unique()) == set(expected_types)
    assert raw[['timestamp','visitorid','event','itemid']].notna().all().all()
    raw_counts = raw.event.value_counts().to_dict()
    duplicates = int(raw.duplicated().sum())
    # No event_id exists: exact duplicates are removed as an analytical convention,
    # not asserted to be confirmed logging errors. Primary user-day metrics invariant.
    events = raw.drop_duplicates().copy()
    events['day'] = (events.timestamp//DAY).astype('int32')
    day_min, day_max = int(events.day.min()), int(events.day.max())
    end_day = day_max-1  # conservatively exclude partial final UTC date
    source_sha = hashlib.sha256(raw_path.read_bytes()).hexdigest()
    assert source_sha == '3745aa83238b1e6d44d8fda209807899f420084398f94ddf745f3cbcfecbf9e7', 'Unexpected source snapshot'
    assert len(raw) == 2756101
    print('Loaded', len(raw), 'events;', duplicates, 'exact duplicate rows', flush=True)
    users = events.groupby('visitorid', as_index=False).agg(first_day=('day','min'))
    assert len(users) == 1407580
    user_days = events[['visitorid','day']].drop_duplicates()
    audit = {'raw_rows':len(raw), 'clean_rows':len(events), 'exact_duplicates_removed':duplicates,
             'raw_event_counts':{k:int(v) for k,v in raw_counts.items()},
             'visitors':len(users), 'items':int(events.itemid.nunique()),
             'transaction_ids':int(events.transactionid.nunique()),
             'transaction_rows':int(events.event.eq('transaction').sum()),
             'purchase_without_transaction_id':int(events.loc[events.event.eq('transaction'),'transactionid'].isna().sum()),
             'min_timestamp_utc':str(pd.to_datetime(events.timestamp.min(),unit='ms',utc=True)),
             'max_timestamp_utc':str(pd.to_datetime(events.timestamp.max(),unit='ms',utc=True)),
             'last_complete_date':str(pd.to_datetime(end_day,unit='D').date()),
             'sha256':source_sha}
    (OUT/'data_audit.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding='utf-8')
    daily = events.groupby('day').agg(events=('event','size'),active_visitors=('visitorid','nunique')).reset_index()
    for evt in expected_types:
        q = events[events.event.eq(evt)].groupby('day').visitorid.nunique()
        daily[evt+'_users'] = daily.day.map(q).fillna(0).astype(int)
        daily[evt+'_penetration'] = daily[evt+'_users']/daily.active_visitors
    daily['date'] = pd.to_datetime(daily.day,unit='D').dt.strftime('%Y-%m-%d')
    daily['boundary_day'] = daily.day.isin([day_min,day_max])
    save(daily, 'daily_usage_penetration')
    events['week'] = week_number(events.day)
    user_days['week'] = week_number(user_days.day)
    weekly = events.groupby('week').agg(active_visitors=('visitorid','nunique'),events=('event','size')).reset_index()
    for evt in ['view','addtocart','transaction']:
        q = events[events.event.eq(evt)].groupby('week').visitorid.nunique()
        weekly[evt+'_users'] = weekly.week.map(q).fillna(0).astype(int)
        weekly[evt+'_penetration'] = weekly[evt+'_users']/weekly.active_visitors
    uw = user_days.groupby(['visitorid','week']).day.size().rename('active_days').reset_index()
    repeat = uw[uw.active_days.ge(2)].groupby('week').visitorid.size()
    weekly['multi_day_users'] = weekly.week.map(repeat).fillna(0).astype(int)
    weekly['multi_day_share'] = weekly.multi_day_users/weekly.active_visitors
    weekly['week_start'] = pd.to_datetime(weekly.week*7-3,unit='D').dt.strftime('%Y-%m-%d')
    weekly['complete_week'] = (weekly.week*7-3 > day_min) & (weekly.week*7+3 <= end_day)
    save(weekly, 'weekly_usage_penetration')
    funnel = save(ordered_item_funnel(events,end_day), 'ordered_item_funnel_7d')
    print('Built usage and ordered item funnel', flush=True)
    ret, activity = retention_table(user_days[['visitorid','day']],users,end_day)
    save(ret, 'exact_day_retention')
    activity['cohort_week'] = week_number(activity.first_day)
    activity['age_week'] = week_number(activity.day)-activity.cohort_week
    cohorts = users.assign(cohort_week=week_number(users.first_day)).groupby('cohort_week').size()
    ca = activity.groupby(['cohort_week','age_week']).visitorid.nunique()
    grid = []
    for cw, size in cohorts.items():
        for age in range(13):
            eligible = (cw+age)*7+3 <= end_day
            active = int(ca.get((cw,age),0)) if eligible else np.nan
            grid.append({'cohort_week':int(cw),'cohort_start':str(pd.to_datetime(cw*7-3,unit='D').date()),
                         'age_week':age,'cohort_visitors':int(size),'fully_observed_target_week':eligible,
                         'initial_partial_cohort':cw*7-3<=day_min,
                         'active_visitors':active,'retention_rate':active/size})
    cohort_table = save(pd.DataFrame(grid),'weekly_cohort_retention')
    # Same complete-follow-up population for the first-7-day feature analysis.
    # Exclude first source week to reduce the left boundary's existing-user mix.
    eligible_users = users[(users.first_day>=day_min+7)&(users.first_day+36<=end_day)].copy()
    excluded = users[~users.visitorid.isin(eligible_users.visitorid)]
    excl_left = excluded[excluded.first_day < day_min+7]
    excl_right = excluded[excluded.first_day+36 > end_day]
    excl_both = excluded[(excluded.first_day < day_min+7) & (excluded.first_day+36 > end_day)]
    save(pd.DataFrame([{'total_visitors': int(len(users)),
                        'landmark_eligible': int(len(eligible_users)),
                        'excluded': int(len(excluded)),
                        'excluded_left_boundary_only': int(len(excl_left)-len(excl_both)),
                        'excluded_right_boundary_only': int(len(excl_right)-len(excl_both)),
                        'excluded_both_boundaries': int(len(excl_both)),
                        'excluded_fraction': float(len(excluded)/len(users))}]), 'followup_eligibility_audit')
    x = events.merge(eligible_users,on='visitorid',how='inner')
    x['age'] = x.day-x.first_day
    obs = x[x.age.between(0,6)].copy()
    obs['is_view'] = obs.event.eq('view').astype('int8')
    obs['is_cart'] = obs.event.eq('addtocart').astype('int8')
    obs['is_buy'] = obs.event.eq('transaction').astype('int8')
    f = obs.groupby('visitorid',as_index=False).agg(
        first_day=('first_day','first'), events_7=('event','size'),
        views_7=('is_view','sum'),carts_7=('is_cart','sum'),purchases_7=('is_buy','sum'),
        active_days_7=('day','nunique'),items_7=('itemid','nunique'),last_age_7=('age','max'))
    f['segment'] = segment_name(f)
    future = x[x.age.between(7,36)]
    first_return = future.groupby('visitorid').age.min()
    f['first_return_age'] = f.visitorid.map(first_return)
    f['return_30'] = f.first_return_age.notna().astype(int)
    for horizon in [7,14,30]:
        f['inactive_'+str(horizon)] = (~f.first_return_age.le(6+horizon)).astype(int)
    future_buy = future[future.event.eq('transaction')].groupby('visitorid').size()
    f['purchase_next30'] = f.visitorid.isin(future_buy.index).astype(int)
    f['return_no_purchase_next30'] = (f.return_30.eq(1) & f.purchase_next30.eq(0)).astype(int)
    middle_day = (int(f.first_day.min())+int(f.first_day.max()))//2
    f['era'] = np.where(f.first_day<=middle_day,'early','late')
    profiles = save(profile_summaries(f),'segment_profiles')
    replication = save(profile_summaries(f,era=True),'segment_temporal_replication')
    balanced = save(balanced_comparison(f),'cart_association_standardized')
    balance = save(covariate_balance(f),'cart_association_balance')
    # First-week activity of users excluded only by the 30-day follow-up window.
    right_only = users[users.first_day.ge(day_min+7) & users.first_day.add(36).gt(end_day)]
    xr = events.merge(right_only, on='visitorid', how='inner')
    xr['age'] = xr.day - xr.first_day
    fr = xr[xr.age.between(0,6)].groupby('visitorid').agg(
        views_7=('event', lambda s: int((s == 'view').sum())),
        events_7=('event', 'size'), active_days_7=('day', 'nunique'))
    save(pd.DataFrame([
        {'group': 'included', 'visitors': int(len(f)),
         'mean_views_7': float(f.views_7.mean()), 'mean_events_7': float(f.events_7.mean()),
         'mean_active_days_7': float(f.active_days_7.mean())},
        {'group': 'excluded_right_boundary_only', 'visitors': int(len(fr)),
         'mean_views_7': float(fr.views_7.mean()), 'mean_events_7': float(fr.events_7.mean()),
         'mean_active_days_7': float(fr.active_days_7.mean())}]), 'followup_exclusion_comparison')
    # Return-time curve, users already have the full 30-day observation horizon.
    return_curve=[]
    for seg, sub in f.groupby('segment'):
        for h in range(1,31):
            returned=int(sub.first_return_age.le(6+h).sum())
            return_curve.append({'segment':seg,'days_after_landmark':h,'eligible_visitors':len(sub),
                                 'returned':returned,'cumulative_return_rate':returned/len(sub)})
    save(pd.DataFrame(return_curve),'return_time_curve')
    # Landmark fields are the only allowable predictors; future outcomes stay separate.
    save(f, 'visitor_landmark_profiles')
    print('Built retention, first-week segments and temporal replication', flush=True)
    # MySQL is an independent implementation for key known-answer checks.
    server = _mysql_connect()
    with server.cursor() as cur:
        cur.execute(f"CREATE DATABASE IF NOT EXISTS `{MYSQL_DB}` CHARACTER SET utf8mb4")
        cur.execute('SELECT VERSION()')
        mysql_version = cur.fetchone()[0]
    server.close()
    con = _mysql_connect(database=MYSQL_DB)
    with con.cursor() as cur:
        # Bulk load without binlog: a large multi-row INSERT otherwise spills its
        # binlog cache to tmpdir and can fill a small system volume.
        cur.execute('SET SESSION sql_log_bin=0')
        for t in ['events', 'first_seen', 'landmark_profiles', 'analysis_config']:
            cur.execute(f'DROP TABLE IF EXISTS `{t}`')
        schema_sql = (ROOT/'sql'/'00_schema.sql').read_text(encoding='utf-8')
        schema_sql = '\n'.join(ln for ln in schema_sql.splitlines() if not ln.strip().startswith('--'))
        for stmt in schema_sql.split(';'):
            if stmt.strip():
                cur.execute(stmt)
        ev = events[['visitorid', 'itemid', 'timestamp', 'day']].copy()
        ev['event'] = events['event'].astype(str)
        _mysql_bulk(cur, 'events', ev, ['visitorid', 'itemid', 'timestamp', 'day', 'event'])
        _mysql_bulk(cur, 'first_seen', users, ['visitorid', 'first_day'])
        lp_cols = ['visitorid', 'era', 'segment', 'events_7', 'return_30', 'purchase_next30',
                   'return_no_purchase_next30', 'inactive_7', 'inactive_14', 'inactive_30']
        _mysql_bulk(cur, 'landmark_profiles', f, lp_cols)
        cur.execute('INSERT INTO analysis_config (end_day) VALUES (%s)', (int(end_day),))
        checks = []
        for h in [1, 7, 30]:
            cur.execute('''SELECT COUNT(DISTINCT e.visitorid) FROM events e
                JOIN first_seen f ON e.visitorid=f.visitorid WHERE e.day=f.first_day+%s
                AND f.first_day+%s<=%s''', (h, h, int(end_day)))
            result = cur.fetchone()[0]
            expected = int(ret.loc[ret.horizon_days.eq(h), 'returned_visitors'].iloc[0])
            assert result == expected
            checks.append({'metric': 'D' + str(h) + ' retained', 'python': expected, 'mysql': int(result), 'pass': True})
        sql_profiles = _mysql_query(cur, '''SELECT segment,COUNT(*) visitors,SUM(return_30) returned,
             SUM(purchase_next30) bought,SUM(return_no_purchase_next30) return_no_purchase
             FROM landmark_profiles GROUP BY segment ORDER BY segment''')
        py = profiles.sort_values('segment')
        assert sql_profiles.visitors.tolist() == py.visitors.tolist()
        assert sql_profiles.returned.tolist() == py.returns_30.tolist()
        assert sql_profiles.return_no_purchase.tolist() == py.return_no_purchase_next30.tolist()
        # Execute deliverable SQL files verbatim (00_schema is skipped).
        for path in sorted((ROOT/'sql').glob('*.sql')):
            if path.name.startswith('00_'):
                continue
            save(_mysql_query(cur, path.read_text(encoding='utf-8')), 'sql_' + path.stem)
        sql_funnel = pd.read_csv(OUT/'sql_02_ordered_item_funnel.csv')
        assert sql_funnel.pairs.tolist() == funnel.pairs.tolist()
        checks.append({'metric': '7d same-item funnel', 'python': funnel.pairs.tolist(),
                       'mysql': sql_funnel.pairs.tolist(), 'pass': True})
    con.close()
    # Retention & segmentation invariants include all at-risk visitors.
    assert int(profiles.visitors.sum())==len(eligible_users)==len(f)
    assert (f.inactive_7>=f.inactive_14).all() and (f.inactive_14>=f.inactive_30).all()
    assert funnel.pairs.is_monotonic_decreasing
    assert raw[['visitorid','timestamp']].drop_duplicates().shape[0]==events[['visitorid','timestamp']].drop_duplicates().shape[0]
    validation={'checks':checks,'all_pass':True,'eligible_landmark_visitors':len(f),
                'first_week_observation_days':[0,6], 'future_outcome_days':[7,36],
                'temporal_split_first_seen_day':str(pd.to_datetime(middle_day,unit='D').date()),
                'exact_duplicates_do_not_change_user_timestamp_pairs':True,
                'first_source_week_excluded_from_landmarks':True,
                'bootstrap_replicates':1000,'bootstrap_seed':SEED,'bootstrap_unit':'visitor',
                'mysql_server_version':mysql_version,'mysql_database':MYSQL_DB,
                'followup_exclusion':{'total_visitors':int(len(users)),
                    'landmark_eligible':int(len(eligible_users)),
                    'excluded':int(len(excluded)),
                    'excluded_fraction':float(len(excluded)/len(users))},
                'multiplicity_note':'era and threshold comparisons are exploratory; no multiplicity correction applied',
                'elapsed_seconds':round(time.time()-start,1)}
    (OUT/'validation.json').write_text(json.dumps(validation,ensure_ascii=False,indent=2),encoding='utf-8')
    plot_results(daily,weekly,funnel,ret,cohort_table,profiles,replication,balanced,balance)
    print(json.dumps({'audit':audit,'retention':ret.to_dict('records'),
                      'segments':profiles.to_dict('records'),'validation':validation},ensure_ascii=False),flush=True)


def plot_results(daily,weekly,funnel,ret,cohort,profiles,replication,balanced,balance):
    plt.rcParams.update({'font.family':'Microsoft YaHei','font.size':10,
                         'axes.spines.top':False,'axes.spines.right':False,
                         'axes.unicode_minus':False,'savefig.dpi':160})
    navy,teal,orange='#173C57','#148779','#D88B38'
    fig,ax=plt.subplots(figsize=(9,3.8))
    d=daily[~daily.boundary_day]
    ax.plot(pd.to_datetime(d.date),d.active_visitors,color=navy,lw=1,alpha=.4,label='日活跃访客')
    ax.plot(pd.to_datetime(d.date),d.active_visitors.rolling(7,min_periods=7).mean(),color=teal,lw=2,label='7日移动均值')
    ax.set(title='观察到的访客活跃规模',ylabel='去重匿名访客数 / UTC日');ax.legend(frameon=False)
    fig.tight_layout();fig.savefig(ASSETS/'01_usage.png');plt.close(fig)
    fig,ax=plt.subplots(figsize=(9,3.8));w=weekly[weekly.complete_week]
    ax.plot(pd.to_datetime(w.week_start),w.addtocart_penetration,marker='o',label='周加购渗透率',color=teal)
    ax.plot(pd.to_datetime(w.week_start),w.transaction_penetration,marker='o',label='周购买渗透率',color=orange)
    ax.set(title='行为渗透：当周发生该行为的访客 / 当周活跃访客',ylabel='访客占比');ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.legend(frameon=False);fig.tight_layout();fig.savefig(ASSETS/'02_penetration.png');plt.close(fig)
    fig,ax=plt.subplots(figsize=(9,3.8));names=['浏览用户-商品对','随后加购','随后购买']
    bars=ax.barh(names[::-1],funnel.pairs[::-1],color=[orange,teal,navy])
    for b,n,r in zip(bars,funnel.pairs[::-1],funnel.rate_from_entry[::-1]):
        ax.text(b.get_width()+funnel.pairs.max()*.01,b.get_y()+b.get_height()/2,f'{n:,} / {r:.2%}',va='center',fontsize=9)
    ax.set_xlim(0,funnel.pairs.max()*1.38);ax.set(title='同访客、同商品、7天窗口的严格有序漏斗',xlabel='用户-商品对数；相同时间戳不判为先后')
    fig.tight_layout();fig.savefig(ASSETS/'03_funnel.png');plt.close(fig)
    pivot=cohort.pivot(index='cohort_start',columns='age_week',values='retention_rate')
    fig,ax=plt.subplots(figsize=(10,6));mat=np.ma.masked_invalid(pivot.to_numpy(float))
    im=ax.imshow(mat,cmap='YlGnBu',vmin=0,vmax=.10,aspect='auto')
    for i in range(len(pivot)):
        for j in range(len(pivot.columns)):
            v=pivot.iloc[i,j]
            if pd.notna(v):ax.text(j,i,f'{v:.1%}',ha='center',va='center',fontsize=7,color='white' if v>.06 else navy)
    ax.set_yticks(range(len(pivot)));ax.set_yticklabels(pivot.index,fontsize=8)
    ax.set_xticks(range(len(pivot.columns)));ax.set_xticklabels(pivot.columns)
    ax.set(title='首次观察周 cohort：后续周回访留存',xlabel='距首次观察周的周数；空白=观察不足；色阶封顶10%',ylabel='首次观察周（首行覆盖不完整）')
    fig.colorbar(im,ax=ax,format=PercentFormatter(1));fig.tight_layout();fig.savefig(ASSETS/'04_retention.png');plt.close(fig)
    labels={'light_browse':'轻度浏览','engaged_browse':'深度/多日浏览','cart_no_purchase':'加购未买','purchased':'已购买'}
    p=profiles.sort_values('returns_30_rate')
    fig,ax=plt.subplots(figsize=(9,4));x=p.returns_30_rate.to_numpy()
    ax.barh(p.segment.map(labels),x,color=teal)
    ax.errorbar(x,np.arange(len(p)),xerr=np.array([x-p.return30_ci_low,p.return30_ci_high-x]),fmt='none',ecolor=navy,capsize=3)
    for i,r in enumerate(p.itertuples()):ax.text(r.returns_30_rate+.005,i,f'{r.returns_30_rate:.2%}  n={r.visitors:,}',va='center',fontsize=9)
    ax.set_xlim(0,max(x)*1.5);ax.xaxis.set_major_formatter(PercentFormatter(1))
    ax.set(title='首7日行为分层与随后30天回访（95% Wilson区间）',xlabel='回访率；仅纳入完整随访用户，排除数据首周')
    fig.tight_layout();fig.savefig(ASSETS/'05_segment_return.png');plt.close(fig)
    fig,ax=plt.subplots(figsize=(9,3.8));xx=np.arange(len(profiles))
    for i,h in enumerate([7,14,30]):ax.bar(xx+(i-1)*.25,profiles['inactive_'+str(h)+'_rate'],width=.25,label=f'随后{h}天无回访',color=[navy,teal,orange][i])
    ax.set_xticks(xx);ax.set_xticklabels(profiles.segment.map(labels));ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.set(title='沉默阈值敏感性：同一批完整随访用户',ylabel='未观察到回访的占比',ylim=(0,1.08));ax.legend(frameon=False,fontsize=9)
    fig.tight_layout();fig.savefig(ASSETS/'06_inactivity.png');plt.close(fig)
    b=balanced[balanced.outcome.eq('return30')].sort_values('era')
    xx=np.arange(len(b))
    fig,ax=plt.subplots(figsize=(9,4))
    ax.bar(xx-0.2,b.crude_gap,width=.38,label='原始差距',color=orange)
    ax.bar(xx+0.2,b.standardized_gap,width=.38,label='标准化差距',color=teal)
    err=np.array([b.standardized_gap-b.standardized_gap_ci_low,b.standardized_gap_ci_high-b.standardized_gap])
    ax.errorbar(xx+0.2,b.standardized_gap,yerr=err,fmt='none',ecolor=navy,capsize=4,label='95% 自助区间')
    for i,r in enumerate(b.itertuples()):
        ax.text(i-.2,r.crude_gap+.001,f'{r.crude_gap*100:.2f}pp',ha='center',fontsize=9)
        ax.text(i+.2,r.standardized_gap+.001,f'{r.standardized_gap*100:.2f}pp',ha='center',fontsize=9)
    ax.set_xticks(xx);ax.set_xticklabels(b.era.map({'early':'前期','late':'后期'}))
    ax.set(title='加购与回访：原始 vs 标准化差距（访客级 bootstrap 95% CI）',ylabel='随后30天回访率差距')
    ax.yaxis.set_major_formatter(PercentFormatter(1));ax.legend(frameon=False,fontsize=9)
    fig.tight_layout();fig.savefig(ASSETS/'07_cart_gap_ci.png');plt.close(fig)
    cov_labels={'active_days_7':'首周活跃天数','views_7':'首周浏览次数','events_7':'首周事件数'}
    bl=balance.assign(cov_label=balance.covariate.map(cov_labels),era_label=balance.era.map({'early':'前期','late':'后期'}))
    bl=bl.sort_values(['era','covariate'])
    yy=np.arange(len(bl))
    fig,ax=plt.subplots(figsize=(9,4))
    ax.barh(yy,bl.crude_smd,color=orange,alpha=.5,label='原始 SMD')
    ax.scatter(bl.standardized_smd,yy,color=teal,zorder=3,label='标准化后 SMD')
    ax.axvline(.1,color=navy,ls='--',lw=1);ax.axvline(-.1,color=navy,ls='--',lw=1)
    ax.set_yticks(yy);ax.set_yticklabels([f'{r.era_label} · {r.cov_label}' for r in bl.itertuples()],fontsize=9)
    ax.set_xlabel('标准化均值差 (SMD)，>|0.1| 为失衡参考');ax.legend(frameon=False,fontsize=9)
    ax.set(title='加购组 vs 未加购组：首周协变量平衡（事件数未纳入分层，仍残留失衡）')
    fig.tight_layout();fig.savefig(ASSETS/'08_balance.png');plt.close(fig)


if __name__ == '__main__':
    main()
