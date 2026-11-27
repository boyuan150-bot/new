"""Reproduce Bank Marketing tables, quality checks and portfolio figures.
Run: python scripts/analyze.py
"""
from pathlib import Path
import hashlib,json,sqlite3
import pandas as pd
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'data/raw/bank-full.csv'
RESULTS=ROOT/'results';ASSETS=ROOT/'assets'

def summarize(df,dims):
    result=df.groupby(dims,dropna=False,observed=True).agg(
        sample_records=('y','size'),subscribed=('converted','sum')).reset_index()
    result['not_subscribed']=result.sample_records-result.subscribed
    result['conversion_rate']=result.subscribed/result.sample_records
    return result

def main():
    RESULTS.mkdir(exist_ok=True);ASSETS.mkdir(exist_ok=True)
    raw=pd.read_csv(SOURCE,sep=';')
    assert raw.shape==(45211,17), 'Unexpected source shape'
    assert raw.isna().sum().sum()==0
    assert raw.duplicated().sum()==0
    assert set(raw.y)=={'yes','no'}
    assert raw.campaign.ge(1).all()
    assert raw.duration.ge(0).all()
    assert (raw.pdays.eq(-1)==raw.previous.eq(0)).all()
    df=raw.copy();df['converted']=df.y.eq('yes').astype(int)
    df['campaign_group']=pd.cut(df.campaign,[0,1,3,6,np.inf],labels=['本轮1次','本轮2–3次','本轮4–6次','本轮≥7次'])
    df['age_group']=pd.cut(df.age,[0,25,35,45,55,65,np.inf],labels=['≤25','26–35','36–45','46–55','56–65','>65'])
    # left-closed integer ranges: zero must not be labelled as negative.
    df['balance_group']=pd.cut(df.balance,[-np.inf,0,500,2000,5000,np.inf],right=False,labels=['负余额','0–499','500–1999','2000–4999','≥5000'])
    df['previous_group']=pd.cut(df.previous,[-1,0,3,6,np.inf],labels=['无历史联系','历史1–3次','历史4–6次','历史≥7次'])
    specs={name:[name] for name in ['job','marital','education','contact','month','poutcome','campaign_group','age_group','balance_group','previous_group']}
    specs.update(job_contact=['job','contact'],job_campaign=['job','campaign_group'])
    tables={}
    for name,dims in specs.items():
        table=summarize(df,dims)
        assert int(table.sample_records.sum())==len(df)
        assert int(table.subscribed.sum())==int(df.converted.sum())
        table.to_csv(RESULTS/(name+'.csv'),index=False,encoding='utf-8-sig')
        tables[name]=table
    total=len(df);subscribed=int(df.converted.sum())
    assert subscribed==5289
    pd.DataFrame({'step':[1,2],'stage':['营销样本记录','已认购记录'],
                  'sample_records':[total,subscribed],
                  'overall_rate':[1,subscribed/total]}).to_csv(
        RESULTS/'funnel.csv',index=False,encoding='utf-8-sig')
    # Independent SQL engine check; no external database or credentials required.
    with sqlite3.connect(':memory:') as con:
        raw.to_sql('bank_raw',con,index=False)
        sql=pd.read_sql_query("SELECT contact,COUNT(*) n,SUM(y='yes') s,1.0*SUM(y='yes')/COUNT(*) rate FROM bank_raw GROUP BY contact ORDER BY contact",con)
    py=tables['contact'].sort_values('contact')
    assert sql.n.tolist()==py.sample_records.tolist()
    assert sql.s.tolist()==py.subscribed.tolist()
    assert np.allclose(sql.rate,py.conversion_rate,rtol=0,atol=1e-12)
    # Check count-based ratios for filtered subsets, including an empty one.
    cases=[('all',raw),('cellular',raw[raw.contact.eq('cellular')]),('student',raw[raw.job.eq('student')]),('empty',raw.iloc[:0])]
    checks=[]
    for label,subset in cases:
        n=len(subset);s=int(subset.y.eq('yes').sum())
        checks.append({'scope':label,'sample_records':n,'subscribed':s,'rate':s/n if n else None})
    payload={'source_sha256':hashlib.sha256(SOURCE.read_bytes()).hexdigest(),'rows':total,'raw_columns':17,'subscribed':subscribed,'not_subscribed':total-subscribed,'conversion_rate':subscribed/total,'null_cells':int(raw.isna().sum().sum()),'exact_duplicates':int(raw.duplicated().sum()),'sql_python_crosscheck':'PASS','sql_engine':'SQLite','subset_checks':checks}
    (RESULTS/'validation.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
    fonts={f.name for f in font_manager.fontManager.ttflist}
    font=next((x for x in ['Microsoft YaHei','SimHei','Noto Sans CJK SC','Arial Unicode MS'] if x in fonts),'DejaVu Sans')
    plt.rcParams.update({'font.family':font,'axes.unicode_minus':False,'font.size':11,'axes.spines.top':False,'axes.spines.right':False,'axes.spines.left':False,'axes.spines.bottom':False})
    fig=plt.figure(figsize=(13,7),facecolor='#F2F5F9')
    fig.text(.05,.94,'商业银行营销转化分析',size=25,weight='bold',color='#17324D')
    fig.text(.05,.89,'UCI Bank Marketing  |  公开历史数据  |  记录级分析',size=11,color='#62758B')
    for x,label,value in [(0.05,'样本记录','45,211'),(.29,'已认购','5,289'),(.53,'未认购','39,922'),(.77,'认购率','11.70%')]:
        fig.text(x,.79,label,color='#62758B');fig.text(x,.72,value,size=27,weight='bold',color='#17324D')
    ax=fig.add_axes([.08,.16,.38,.43],facecolor='white')
    c=tables['contact'];ax.barh(c.contact,c.conversion_rate*100,color='#16818B',height=.5)
    for i,(_,r) in enumerate(c.iterrows()):ax.text(r.conversion_rate*100+.3,i,f'{r.conversion_rate:.2%}  n={r.sample_records:,}',va='center',fontsize=10)
    ax.set_xlim(0,23);ax.set_xlabel('认购率 %');ax.set_title('渠道转化表现',loc='left',pad=18,weight='bold');ax.tick_params(axis='y',length=0)
    ax=fig.add_axes([.60,.16,.34,.43],facecolor='white')
    c=tables['campaign_group'];ax.barh(c.campaign_group.astype(str),c.conversion_rate*100,color='#16818B',height=.5)
    for i,(_,r) in enumerate(c.iterrows()):ax.text(r.conversion_rate*100+.3,i,f'{r.conversion_rate:.2%}',va='center',fontsize=10)
    ax.invert_yaxis();ax.set_xlim(0,19);ax.set_xlabel('认购率 %');ax.set_title('本轮联系频次',loc='left',pad=18,weight='bold');ax.tick_params(axis='y',length=0)
    fig.text(.05,.045,'结果反映关联，未进行因果验证。完整可筛选看板见 dashboard 目录。',color='#62758B',fontsize=10)
    fig.savefig(ASSETS/'overview.png',dpi=160);plt.close(fig)
    fig,ax=plt.subplots(figsize=(11,4.6),facecolor='#F2F5F9');ax.set_facecolor('#F2F5F9')
    ax.barh([1,0],[total,subscribed],color=['#16818B','#47A5A2'],height=.45)
    ax.set_yticks([1,0],['营销样本记录','已认购记录']);ax.set_xlim(0,53000);ax.set_xticks([]);ax.tick_params(axis='y',length=0)
    ax.text(total+700,1,f'{total:,}  /  100%',va='center',fontsize=13)
    ax.text(subscribed+700,0,f'{subscribed:,}  /  {subscribed/total:.2%}',va='center',fontsize=13)
    ax.set_title('两步认购转化漏斗',loc='left',fontsize=20,weight='bold',pad=25,color='#17324D')
    fig.text(.13,.035,'没有接通或意向事件；未认购不是永久流失。',color='#62758B',fontsize=11)
    fig.subplots_adjust(left=.18,right=.96,bottom=.16,top=.78)
    fig.savefig(ASSETS/'funnel.png',dpi=160);plt.close(fig)
    print(json.dumps(payload,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
