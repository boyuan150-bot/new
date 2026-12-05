"""Reproducible RetailRocket analysis. UTC; first-observed, not registration cohorts.

Run from any directory: python scripts/analyze.py
"""
from pathlib import Path
import hashlib
import json
import sqlite3
import sys
import time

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
        inactive_7=('inactive_7', 'sum'), inactive_14=('inactive_14', 'sum'),
        inactive_30=('inactive_30', 'sum')).reset_index()
    for k in ['returns_30', 'purchases_next30', 'inactive_7', 'inactive_14', 'inactive_30']:
        p[k+'_rate'] = p[k]/p.visitors
    ci = [wilson(r.returns_30, r.visitors) for r in p.itertuples()]
    p['return30_ci_low'] = [c[0] for c in ci]
    p['return30_ci_high'] = [c[1] for c in ci]
    return p


def balanced_comparison(features):
    """Exploratory association: cart use vs no cart, within observed engagement.

    Exclude first-week buyers. Common support requires >=30 in each group.
    This does NOT remove all confounding and is not a treatment effect.
    """
    f = features[features.purchases_7.eq(0)].copy()
    f['cart_user'] = f.carts_7.gt(0).astype(int)
    f['active_bin'] = pd.cut(f.active_days_7, [0,1,2,7], labels=['1','2','3-7'])
    f['view_bin'] = pd.cut(f.views_7, [-1,1,4,9,np.inf], labels=['0-1','2-4','5-9','10+'])
    strata = f.groupby(['era','active_bin','view_bin','cart_user'], observed=True).agg(
        visitors=('visitorid','size'), returned=('return_30','sum'),
        bought=('purchase_next30','sum')).reset_index()
    save(strata, 'cart_association_strata')
    rows = []
    for era, sub in f.groupby('era'):
        s = strata[strata.era.eq(era)]
        counts = s.pivot_table(index=['active_bin','view_bin'], columns='cart_user', values='visitors', observed=True)
        counts = counts.reindex(columns=[0,1]).fillna(0)
        support = counts[(counts[0]>=30)&(counts[1]>=30)]
        keys = support.reset_index()[['active_bin','view_bin']]
        common = s.merge(keys, on=['active_bin','view_bin'])
        total_support = float(support.sum().sum())
        for outcome, col in [('return30','returned'), ('purchase30','bought')]:
            rates = common.pivot_table(index=['active_bin','view_bin'],columns='cart_user',values=col, observed=True)/support
            rates = rates.reindex(support.index)
            weights = support.sum(axis=1)/total_support if total_support else support.sum(axis=1)
            std0 = float((weights*rates[0]).sum()) if len(support) else np.nan
            std1 = float((weights*rates[1]).sum()) if len(support) else np.nan
            outcome_col = 'return_30' if outcome=='return30' else 'purchase_next30'
            rows.append({'era': era, 'outcome': outcome,
                         'no_cart_visitors': int(sub.cart_user.eq(0).sum()),
                         'cart_visitors': int(sub.cart_user.eq(1).sum()),
                         'crude_no_cart': sub.loc[sub.cart_user.eq(0),outcome_col].mean(),
                         'crude_cart': sub.loc[sub.cart_user.eq(1),outcome_col].mean(),
                         'standardized_no_cart':std0, 'standardized_cart':std1,
                         'standardized_gap':std1-std0, 'common_support_strata':len(support),
                         'common_support_visitors':int(total_support),
                         'support_fraction': total_support/len(sub)})
    return pd.DataFrame(rows)


def main():
    start = time.time()
    OUT.mkdir(exist_ok=True)
    ASSETS.mkdir(exist_ok=True)
    raw_path = ROOT / 'data/raw/events.csv'
    raw = pd.read_csv(raw_path, dtype={'timestamp':'int64','visitorid':'int32',
                                     'event':'category','itemid':'int32'})
    expected_types = {'view','addtocart','transaction'}
    assert set(raw.event.unique()) == expected_types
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
    middle_day = (int(f.first_day.min())+int(f.first_day.max()))//2
    f['era'] = np.where(f.first_day<=middle_day,'early','late')
    profiles = save(profile_summaries(f),'segment_profiles')
    replication = save(profile_summaries(f,era=True),'segment_temporal_replication')
    balanced = save(balanced_comparison(f),'cart_association_standardized')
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
    # SQLite is an independent implementation for key known-answer checks.
    db = ROOT/'data/analysis.sqlite'
    with sqlite3.connect(db) as con:
        con.execute('PRAGMA journal_mode=OFF')
        con.execute('PRAGMA synchronous=OFF')
        events[['visitorid','itemid','timestamp','day','event']].to_sql('events',con,index=False,if_exists='replace',chunksize=50000)
        users.to_sql('first_seen',con,index=False,if_exists='replace')
        f.to_sql('landmark_profiles',con,index=False,if_exists='replace',chunksize=50000)
        con.execute('CREATE INDEX IF NOT EXISTS idx_events_visitor_day ON events(visitorid,day)')
        con.execute('CREATE INDEX IF NOT EXISTS idx_first_seen_id ON first_seen(visitorid)')
        checks=[]
        for h in [1,7,30]:
            result=con.execute('''SELECT COUNT(DISTINCT e.visitorid) FROM events e
                JOIN first_seen f USING(visitorid) WHERE e.day=f.first_day+?
                AND f.first_day+?<=?''',(h,h,end_day)).fetchone()[0]
            expected=int(ret.loc[ret.horizon_days.eq(h),'returned_visitors'].iloc[0])
            assert result==expected
            checks.append({'metric':'D'+str(h)+' retained','python':expected,'sqlite':int(result),'pass':True})
        sql_profiles=pd.read_sql_query('''SELECT segment,COUNT(*) visitors,SUM(return_30) returned,
             SUM(purchase_next30) bought FROM landmark_profiles GROUP BY segment ORDER BY segment''',con)
        py=profiles.sort_values('segment')
        assert sql_profiles.visitors.tolist()==py.visitors.tolist()
        assert sql_profiles.returned.tolist()==py.returns_30.tolist()
        # Execute deliverable SQL files verbatim using a single-parameter table.
        pd.DataFrame([{'end_day':end_day}]).to_sql('analysis_config',con,index=False,if_exists='replace')
        for path in sorted((ROOT/'sql').glob('*.sql')):
            if path.name.startswith('00_'):
                continue
            table=pd.read_sql_query(path.read_text(encoding='utf-8'),con)
            save(table,'sql_'+path.stem)
        sql_funnel=pd.read_csv(OUT/'sql_02_ordered_item_funnel.csv')
        assert sql_funnel.pairs.tolist()==funnel.pairs.tolist()
        checks.append({'metric':'7d same-item funnel','python':funnel.pairs.tolist(),
                       'sqlite':sql_funnel.pairs.tolist(),'pass':True})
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
                'elapsed_seconds':round(time.time()-start,1)}
    (OUT/'validation.json').write_text(json.dumps(validation,ensure_ascii=False,indent=2),encoding='utf-8')
    plot_results(daily,weekly,funnel,ret,cohort_table,profiles,replication,balanced)
    print(json.dumps({'audit':audit,'retention':ret.to_dict('records'),
                      'segments':profiles.to_dict('records'),'validation':validation},ensure_ascii=False),flush=True)


def plot_results(daily,weekly,funnel,ret,cohort,profiles,replication,balanced):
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


if __name__ == '__main__':
    main()
