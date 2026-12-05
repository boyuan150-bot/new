"""Rebuild the portable Power BI project from the validated aggregate tables."""
import csv
import json
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "PowerBI"
REPORT = OUT / "Visitors.Report"
MODEL = OUT / "Visitors.SemanticModel"
DEF = REPORT / "definition"
BASE = "https://developer.microsoft.com/json-schemas/fabric/item/"
tables = []
pages = []


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def rows(filename):
    with (ROOT / "results" / (filename + ".csv")).open(encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


def table(name, fields, records, measures):
    columns = []
    declarations = []
    for label, kind in fields:
        columns.append(dict(name=label, dataType=kind, sourceColumn=label, summarizeBy="none"))
        declarations.append(label + "=" + {"int64": "Int64.Type", "double": "number", "string": "text"}[kind])
    literals = []
    for record in records:
        assert len(record) == len(fields)
        values = [json.dumps(str(v), ensure_ascii=False) if kind == "string" else str(v)
                  for v, (_, kind) in zip(record, fields)]
        literals.append("{" + ",".join(values) + "}")
    query = "#table(type table [" + ",".join(declarations) + "], {" + ",\n".join(literals) + "})"
    tables.append(dict(name=name, columns=columns, measures=[
        dict(name=n, expression=e, formatString=f) for n, e, f in measures],
        partitions=[dict(name=name, mode="import", source=dict(type="m", expression=query))]))


def ratio(table_name, name, num, den):
    return name, f"DIVIDE(SUM('{table_name}'[{num}]), SUM('{table_name}'[{den}]))", "0.00%"


T, I, D = "string", "int64", "double"
week = "完整自然周"
table(week, [("周起始日", T), ("活跃人数", I), ("加购人数", I), ("购买人数", I)],
      [(r["week_start"], r["active_visitors"], r["addtocart_users"], r["transaction_users"])
       for r in rows("weekly_usage_penetration") if r["complete_week"] == "True"],
      [("周活跃访客", f"SELECTEDVALUE('{week}'[活跃人数])", "#,0"),
       ratio(week, "加购渗透率", "加购人数", "活跃人数"), ratio(week, "购买渗透率", "购买人数", "活跃人数")])
funnel = "同商品七天漏斗"
stages = {"view_pair": "1 浏览", "ordered_cart_pair": "2 加购", "ordered_purchase_pair": "3 购买"}
table(funnel, [("阶段", T), ("组合数", I), ("入口比例", D)],
      [(stages[r["stage"]], r["pairs"], r["rate_from_entry"]) for r in rows("ordered_item_funnel_7d")],
      [("访客商品对数", f"SELECTEDVALUE('{funnel}'[组合数])", "#,0"),
       ("占浏览入口", f"SELECTEDVALUE('{funnel}'[入口比例])", "0.00%")])
ret = "精确日留存"
table(ret, [("距首次观察天数", I), ("可随访人数", I), ("当日回访人数", I)],
      [(r["horizon_days"], r["eligible_visitors"], r["returned_visitors"]) for r in rows("exact_day_retention")],
      [ratio(ret, "当日留存率", "当日回访人数", "可随访人数")])
seg = "首周分层"
labels = dict(cart_no_purchase="加购未买", engaged_browse="多日或深度浏览", light_browse="轻度浏览", purchased="已购买")
period = dict(early="前期", late="后期")
table(seg, [("时期", T), ("首周行为", T), ("人数", I), ("回访人数", I), ("购买人数", I)],
      [(period[r["era"]], labels[r["segment"]], r["visitors"], r["returns_30"], r["purchases_next30"])
       for r in rows("segment_temporal_replication")],
      [ratio(seg, "随后30天回访率", "回访人数", "人数"), ratio(seg, "随后30天购买率", "购买人数", "人数")])
adj = "加购与回访"
records = []
for r in rows("cart_association_standardized"):
    if r["outcome"] == "return30":
        records.append((period[r["era"]], float(r["crude_cart"])-float(r["crude_no_cart"]),
                        float(r["standardized_gap"]), float(r["standardized_gap_ci_low"]),
                        float(r["standardized_gap_ci_high"]), float(r["standardized_rr"]),
                        float(r["standardized_rr_ci_low"]), float(r["standardized_rr_ci_high"])))
table(adj, [("时期", T), ("粗差值", D), ("调整后差值", D), ("调整后下界", D), ("调整后上界", D),
            ("标准化风险比", D), ("风险比下界", D), ("风险比上界", D)], records,
      [(n, f"100 * SELECTEDVALUE('{adj}'[{c}])", '0.00') for n, c in
           [("原始差距", "粗差值"), ("标准化差距", "调整后差值"),
            ("标准化差距下界", "调整后下界"), ("标准化差距上界", "调整后上界")]] +
      [(n, f"SELECTEDVALUE('{adj}'[{c}])", '0.00') for n, c in
           [("标准化风险比", "标准化风险比"), ("风险比下界", "风险比下界"), ("风险比上界", "风险比上界")]])
habit = "沉默观察"
table(habit, [("观察日", T), ("距上次访问天数", T), ("样本数", I), ("沉默人数", I)],
      [(r["cutoff"], r["group"].replace("8-14","08–14").replace("1-2","01–02").replace("3-4","03–04").replace("5-7","05–07"), r["visitors"], r["inactive_next30"])
       for r in rows("habit_inactivity_replication") if r["dimension"] == "recency_band"],
      [ratio(habit, "随后30天无回访率", "沉默人数", "样本数")])


def identity(key):
    return uuid.uuid5(uuid.NAMESPACE_URL, "retailrocket/" + key).hex[:20]


def page(title):
    name = identity(title)
    pages.append(name)
    save(DEF / "pages" / name / "page.json", {
        "$schema": BASE+"report/definition/page/2.0.0/schema.json", "name": name,
        "displayName": title, "displayOption": "FitToPage", "height": 720, "width": 1280})
    return name


def visual(page_id, title, kind, table_name, roles, pos):
    name = identity(page_id + title)
    model = next(t for t in tables if t["name"] == table_name)
    columns = {c["name"] for c in model["columns"]}
    measures = {m["name"] for m in model["measures"]}
    query = {}
    for role, fields in roles.items():
        projections = []
        for field in fields:
            assert field in columns | measures
            ref = {"Expression": {"SourceRef": {"Entity": table_name}}, "Property": field}
            projections.append({"field": {"Column" if field in columns else "Measure": ref},
                                "queryRef": table_name+"."+field})
        query[role] = {"projections": projections}
    x, y, w, h = pos
    settings = {"queryState": query}
    if "Category" in query:
        settings["sortDefinition"] = {"sort":[{"field":query["Category"]["projections"][0]["field"],"direction":"Ascending"}]}
    save(DEF/"pages"/page_id/"visuals"/name/"visual.json", {
        "$schema": BASE+"report/definition/visualContainer/2.1.0/schema.json", "name": name,
        "position": dict(x=x, y=y, width=w, height=h, z=y+x, tabOrder=y+x),
        "visual": {"visualType":kind, "query":settings, "visualContainerObjects":{"title":[{"properties":{
            "show":{"expr":{"Literal":{"Value":"true"}}}, "text":{"expr":{"Literal":{"Value":"'"+title+"'"}}}}}]}}})


def chart(p, title, kind, t, axis, metrics, pos):
    visual(p, title, kind, t, {"Category":[axis], "Y":metrics}, pos)


top, bottom = (30,20,1220,325), (30,365,1220,325)
left, right = (30,25,596,660), (649,25,600,660)
p = page("01 使用与渗透")
chart(p,"完整自然周的活跃访客","lineChart",week,"周起始日",["周活跃访客"],top)
chart(p,"当周活跃访客中，有多少人加购或购买？","lineChart",week,"周起始日",["加购渗透率","购买渗透率"],bottom)
p = page("02 转化与留存")
visual(p,"同访客、同商品的七天有序转化","tableEx",funnel,{"Values":["阶段","访客商品对数","占浏览入口"]},left)
chart(p,"首次观察后的第 1、7、30 天回访","clusteredColumnChart",ret,"距首次观察天数",["当日留存率"],right)
p = page("03 人群与运营目标")
visual(p,"选择访客时期","slicer",seg,{"Values":["时期"]},(30,20,220,675))
for i, m in enumerate(["随后30天回访率","随后30天购买率"]):
    chart(p,m,"clusteredBarChart",seg,"首周行为",[m],(275,20+345*i,975,320))
p = page("04 加购与回访")
chart(p,"加购组比未加购组高出多少个百分点？按首周活跃天数、浏览次数标准化","clusteredColumnChart",adj,"时期",["原始差距","标准化差距"],(30,20,1220,320))
chart(p,"标准化风险比（访客级 bootstrap 95% 区间）","clusteredColumnChart",adj,"时期",["标准化风险比","风险比下界","风险比上界"],(30,360,1220,320))
p = page("05 沉默预警")
visual(p,"选择观察日","slicer",habit,{"Values":["观察日"]},(30,20,230,670))
chart(p,"距上次访问越久，随后 30 天无回访的比例如何变化？","clusteredColumnChart",habit,"距上次访问天数",["随后30天无回访率"],(280,20,970,670))

save(OUT/"访客行为研究.pbip", {"version":"1.0","artifacts":[{"report":{"path":REPORT.name}}],"settings":{"enableAutoRecovery":True}})
save(REPORT/"definition.pbir", {"version":"4.0","datasetReference":{"byPath":{"path":"../"+MODEL.name}}})
save(MODEL/"definition.pbism", {"version":"1.0","settings":{}})
save(MODEL/"model.bim", {"name":"Visitors","compatibilityLevel":1550,"model":{
    "culture":"zh-CN","defaultPowerBIDataSourceVersion":"powerBI_V3","tables":tables}})
save(DEF/"version.json", {"$schema":BASE+"report/definition/versionMetadata/1.0.0/schema.json","version":"2.0.0"})
save(DEF/"report.json", {"$schema":BASE+"report/definition/report/2.1.0/schema.json",
    "themeCollection":{"baseTheme":{"name":"CY24SU06","reportVersionAtImport":"5.55","type":"SharedResources"}}})
save(DEF/"pages"/"pages.json", {"$schema":BASE+"report/definition/pagesMetadata/1.0.0/schema.json","pageOrder":pages,"activePageName":pages[0]})
