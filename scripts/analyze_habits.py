"""Established-visitor habits before two historical landmark dates.

Features are strictly before the landmark; labels are the next 30 days.
No permanent churn or psychological motives are inferred.
"""
from pathlib import Path
import json
import numpy as np
import pandas as pd
from analyze import DAY, wilson, save, OUT

ROOT=Path(__file__).resolve().parents[1]

def build_snapshot(e, cutoff):
    c=int(pd.Timestamp(cutoff,tz='UTC').value//1_000_000//DAY)
    first=e.groupby('visitorid').day.min()
    established=first[first<=c-28].index
    x=e[e.day.between(c-28,c-1)&e.visitorid.isin(established)].copy()
    x['last7']=x.day.ge(c-7).astype(int)
    x['prior7']=x.day.between(c-14,c-8).astype(int)
    x['cart14']=(x.event.eq('addtocart')&x.day.ge(c-14)).astype(int)
    x['buy28']=x.event.eq('transaction').astype(int)
    p=x.groupby('visitorid',as_index=False).agg(last_day=('day','max'),
        events_last7=('last7','sum'),events_prior7=('prior7','sum'),
        carts14=('cart14','sum'),purchases28=('buy28','sum'))
    p=p[p.last_day.ge(c-14)].copy()
    p['recency_days']=c-p.last_day
    p['trend']=np.select([p.events_last7.eq(0),p.events_prior7.eq(0),
                          p.events_last7.lt(.5*p.events_prior7),
                          p.events_last7.gt(2*p.events_prior7)],
                         ['silent_last7','recently_reactivated','declining','rising'],default='stable')
    future=e[e.day.between(c,c+29)]
    future_users=future.visitorid.unique()
    buyers=future.loc[future.event.eq('transaction'),'visitorid'].unique()
    p['inactive_next30']=(~p.visitorid.isin(future_users)).astype(int)
    p['purchase_next30']=p.visitorid.isin(buyers).astype(int)
    p['cutoff']=cutoff
    rows=[]
    for dims,values in [('trend',p.trend),('recency_band',pd.cut(p.recency_days,[0,2,4,7,14],labels=['1-2','3-4','5-7','8-14']))]:
        q=p.assign(group=values).groupby('group',observed=True).agg(
            visitors=('visitorid','size'),inactive=('inactive_next30','sum'),
            buying=('purchase_next30','sum'),mean_events_last7=('events_last7','mean'),
            mean_events_prior7=('events_prior7','mean')).reset_index()
        for r in q.itertuples():
            lo,hi=wilson(r.inactive,r.visitors)
            rows.append({'cutoff':cutoff,'dimension':dims,'group':str(r.group),
                'visitors':r.visitors,'inactive_next30':r.inactive,
                'inactive_rate':r.inactive/r.visitors,'inactive_ci_low':lo,'inactive_ci_high':hi,
                'purchase_next30_rate':r.buying/r.visitors,
                'mean_events_last7':r.mean_events_last7,'mean_events_prior7':r.mean_events_prior7})
    return p,pd.DataFrame(rows)

def main():
    e=pd.read_csv(ROOT/'data/raw/events.csv',dtype={'visitorid':'int32','itemid':'int32','event':'category'}).drop_duplicates()
    e['day']=(e.timestamp//DAY).astype('int32')
    cutoff_dates=['2015-07-15','2015-08-15']
    profiles=[];summaries=[]
    for cutoff in cutoff_dates:
        p,s=build_snapshot(e,cutoff)
        profiles.append(p);summaries.append(s)
    p=pd.concat(profiles,ignore_index=True);s=pd.concat(summaries,ignore_index=True)
    save(p,'established_visitor_snapshots');save(s,'habit_inactivity_replication')
    # 30-minute inactivity is an explicit analytical session convention.
    ordered=e.sort_values(['visitorid','timestamp'],kind='mergesort').reset_index(drop=True)
    new_user=ordered.visitorid.ne(ordered.visitorid.shift())
    # Already sorted by visitor. A global diff plus a new-user reset avoids
    # materializing 1.4m per-visitor groups in older pandas implementations.
    gap=ordered.timestamp.diff()
    ordered['session_id']=(new_user|gap.gt(30*60*1000)).cumsum()
    ordered['cart']=ordered.event.eq('addtocart').astype(int)
    ordered['buy']=ordered.event.eq('transaction').astype(int)
    sess=ordered.groupby('session_id').agg(visitorid=('visitorid','first'),
        start_ts=('timestamp','min'),end_ts=('timestamp','max'),
        events=('timestamp','size'),items=('itemid','nunique'),carts=('cart','sum'),buys=('buy','sum'))
    sess['duration_seconds']=(sess.end_ts-sess.start_ts)/1000
    sess['session_type']=np.select([sess.buys.gt(0),sess.carts.gt(0)],['purchase_observed','cart_no_purchase'],default='browse_only')
    summary=sess.groupby('session_type').agg(sessions=('visitorid','size'),
        visitors=('visitorid','nunique'),median_events=('events','median'),
        p90_events=('events',lambda v:v.quantile(.9)),median_items=('items','median'),
        median_observed_seconds=('duration_seconds','median')).reset_index()
    save(summary,'session_habits')
    # Conditional session summaries describe outcomes, not deployable predictors.
    habit_audit={'cutoffs':cutoff_dates,'established_definition':'first observed >=28 days before cutoff; active in preceding 14 days',
        'features':'days cutoff-28 through cutoff-1','outcomes':'days cutoff through cutoff+29',
        'snapshot_rows':len(p),'unique_snapshot_visitors':int(p.visitorid.nunique()),
        'session_count':len(sess),'session_idle_threshold_minutes':30,
        'sessions_with_one_event':int(sess.events.eq(1).sum()),
        'all_future_windows_complete':bool(max(pd.Timestamp(d,tz='UTC').value//1_000_000//DAY+29 for d in cutoff_dates)<int(e.day.max()))}
    assert habit_audit['all_future_windows_complete']
    (OUT/'habits_audit.json').write_text(json.dumps(habit_audit,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'audit':habit_audit,'summary':s.to_dict('records')},ensure_ascii=False))

if __name__=='__main__':
    main()
