"""Sensitivity to UTC day boundaries and the exploratory browse-depth threshold."""
from pathlib import Path
import json
import platform
import sqlite3
import numpy as np
import pandas as pd
import scipy
import matplotlib
from analyze import DAY, OUT, save

ROOT=Path(__file__).resolve().parents[1]

def main():
    e=pd.read_csv(ROOT/'data/raw/events.csv',usecols=['timestamp','visitorid'],dtype='int64')
    records=[]
    for hours in [-3,0,3,8]:
        d=e.assign(day=((e.timestamp+hours*3600000)//DAY).astype('int32'))[['visitorid','day']].drop_duplicates()
        first=d.groupby('visitorid').day.min()
        end=int(d.day.max())-1
        d['first_day']=d.visitorid.map(first)
        for h in [1,7,30]:
            eligible=int(first.le(end-h).sum())
            returned=int(((d.day-d.first_day).eq(h)&d.day.le(end)).sum())
            records.append({'utc_offset_hours':hours,'horizon_days':h,'eligible_visitors':eligible,
                            'returned_visitors':returned,'retention_rate':returned/eligible,
                            'last_complete_local_day':str(pd.to_datetime(end,unit='D').date())})
    save(pd.DataFrame(records),'timezone_sensitivity')
    f=pd.read_csv(OUT/'visitor_landmark_profiles.csv')
    segs=[]
    for threshold in [3,5,10]:
        label=np.select([f.purchases_7.gt(0),f.carts_7.gt(0),
                          f.active_days_7.ge(2)|f.views_7.ge(threshold)],
                         ['purchased','cart_no_purchase','engaged_browse'],default='light_browse')
        q=f.assign(segment=label).groupby(['era','segment']).agg(
            visitors=('visitorid','size'),return30_rate=('return_30','mean'),
            purchase30_rate=('purchase_next30','mean')).reset_index()
        q.insert(0,'browse_depth_threshold',threshold);segs.append(q)
    save(pd.concat(segs,ignore_index=True),'segmentation_threshold_sensitivity')
    # Confirm baseline calculations recover the main table exactly.
    base=pd.read_csv(OUT/'exact_day_retention.csv').sort_values('horizon_days')
    zero=pd.DataFrame(records).query('utc_offset_hours==0').sort_values('horizon_days')
    assert base.returned_visitors.tolist()==zero.returned_visitors.tolist()
    assert base.eligible_visitors.tolist()==zero.eligible_visitors.tolist()
    meta={'python':platform.python_version(),'pandas':pd.__version__,'numpy':np.__version__,
          'scipy':scipy.__version__,'matplotlib':matplotlib.__version__,'sqlite':sqlite3.sqlite_version,
          'timezone_baseline_matches_main_analysis':True}
    (OUT/'runtime_and_sensitivity_validation.json').write_text(json.dumps(meta,indent=2),encoding='utf-8')
    print(json.dumps({'timezone':records,'validation':meta},ensure_ascii=False))

if __name__=='__main__':
    main()
