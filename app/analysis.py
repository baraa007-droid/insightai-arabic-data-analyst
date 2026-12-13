"""InsightAI analysis engine.

Pure-stdlib data analysis: no pandas, no API keys, no paid services.
Everything (profiling, correlations, anomalies, forecasting and the
Arabic/English natural-language answers) is computed locally with
transparent, rule-based statistics.
"""
from __future__ import annotations

import csv
import io
import math
import re
import statistics
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta

MAX_ROWS = 20000
MAX_COLS = 60

DATE_FORMATS = (
    "%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y",
    "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d.%m.%Y", "%Y%m%d",
)

# Arabic/English synonyms that help the question parser find columns.
SYNONYMS = {
    "مبيعات": ["sales", "revenue", "amount", "المبيعات", "إيرادات", "ايرادات"],
    "ربح": ["profit", "الربح", "أرباح", "ارباح"],
    "سعر": ["price", "السعر", "تكلفة", "cost"],
    "كمية": ["quantity", "qty", "الكمية", "عدد"],
    "مدينة": ["city", "المدينة", "منطقة", "region"],
    "منتج": ["product", "المنتج", "صنف", "category", "فئة"],
    "تاريخ": ["date", "التاريخ", "يوم", "شهر"],
    "عميل": ["customer", "client", "العميل", "زبون"],
    "عمر": ["age", "العمر"],
    "راتب": ["salary", "الراتب", "دخل", "income"],
}


def _clean_number(text: str):
    t = text.strip().replace(",", "").replace("٪", "").replace("%", "")
    t = t.replace("٫", ".").replace("٬", "")
    # Arabic-Indic digits -> western digits
    t = t.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    if t.startswith("(") and t.endswith(")"):
        t = "-" + t[1:-1]
    try:
        v = float(t)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def _parse_date(text: str):
    t = text.strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(t, fmt)
        except ValueError:
            continue
    return None


def _rows_to_dataset(rows):
    rows = [[("" if c is None else str(c).strip()) for c in r] for r in rows]
    rows = [r for r in rows if any(c for c in r)]
    if rows:  # trim trailing all-empty columns (Excel pads to max_col)
        width = max((max((i for i, c in enumerate(r) if c), default=-1) + 1) for r in rows)
        rows = [r[:width] for r in rows]
    if len(rows) < 2:
        raise ValueError("الملف يحتاج صف عناوين وصف بيانات واحد على الأقل")
    header = [h or f"column_{i+1}" for i, h in enumerate(rows[0][:MAX_COLS])]
    seen: Counter = Counter(); columns = []
    for h in header:
        seen[h] += 1
        columns.append(h if seen[h] == 1 else f"{h}_{seen[h]}")
    records = [{columns[i]: (r[i] if i < len(r) else "") for i in range(len(columns))}
               for r in rows[1:MAX_ROWS + 1]]
    return columns, records


def _cell_text(value):
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time.min else value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def parse_excel(raw: bytes, filename: str = ""):
    """Parse .xlsx (openpyxl) or legacy .xls (xlrd); first non-empty sheet."""
    name = (filename or "").lower()
    is_xls = name.endswith(".xls") and not name.endswith(".xlsx")
    # Magic bytes win over a misleading extension.
    if raw[:8] == bytes.fromhex("D0CF11E0A1B11AE1"):
        is_xls = True
    elif raw[:2] == b"PK":
        is_xls = False
    try:
        if is_xls:
            import xlrd
            book = xlrd.open_workbook(file_contents=raw)
            for sheet in book.sheets():
                rows = []
                for r in range(min(sheet.nrows, MAX_ROWS + 1)):
                    row = []
                    for c in range(min(sheet.ncols, MAX_COLS)):
                        cell = sheet.cell(r, c)
                        if cell.ctype == xlrd.XL_CELL_DATE:
                            row.append(_cell_text(xlrd.xldate_as_datetime(cell.value, book.datemode)))
                        elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                            row.append(_cell_text(bool(cell.value)))
                        elif cell.ctype == xlrd.XL_CELL_EMPTY:
                            row.append("")
                        else:
                            row.append(_cell_text(cell.value))
                    rows.append(row)
                if sum(1 for r in rows if any(r)) >= 2:
                    return _rows_to_dataset(rows)
            raise ValueError("ملف Excel فارغ أو ما فيه بيانات كفاية")
        from openpyxl import load_workbook
        book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        try:
            for sheet in book.worksheets:
                rows = [[_cell_text(c) for c in row]
                        for row in sheet.iter_rows(min_row=1, max_row=MAX_ROWS + 1,
                                                   max_col=MAX_COLS, values_only=True)]
                if sum(1 for r in rows if any(r)) >= 2:
                    return _rows_to_dataset(rows)
        finally:
            book.close()
        raise ValueError("ملف Excel فارغ أو ما فيه بيانات كفاية")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("تعذّرت قراءة ملف Excel — تأكد أنه .xlsx أو .xls سليم") from exc


def parse_upload(raw: bytes, filename: str = ""):
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xls")) or raw[:2] == b"PK" or raw[:8] == bytes.fromhex("D0CF11E0A1B11AE1"):
        return parse_excel(raw, filename)
    return parse_csv(raw)


def parse_csv(raw: bytes) -> tuple[list[str], list[dict]]:
    """Decode and parse CSV bytes into (columns, row dicts of raw strings)."""
    text = None
    for enc in ("utf-8-sig", "utf-8", "cp1256", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("تعذّرت قراءة الملف — تأكد أنه CSV أو Excel سليم")
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    return _rows_to_dataset(list(reader))


def infer_types(columns, records) -> dict[str, str]:
    types = {}
    for col in columns:
        values = [r[col] for r in records if r[col] != ""]
        if not values:
            types[col] = "empty"
            continue
        numeric = sum(1 for v in values if _clean_number(v) is not None)
        dates = sum(1 for v in values if _parse_date(v) is not None)
        if numeric / len(values) >= 0.85:
            types[col] = "numeric"
        elif dates / len(values) >= 0.85:
            types[col] = "date"
        else:
            types[col] = "categorical"
    return types


def numeric_values(records, col) -> list[float]:
    out = []
    for r in records:
        v = _clean_number(r[col]) if r[col] != "" else None
        if v is not None:
            out.append(v)
    return out


def _quantile(sorted_vals, q):
    if not sorted_vals:
        return None
    pos = (len(sorted_vals) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    if lo == hi:
        return sorted_vals[int(pos)]
    return sorted_vals[lo] * (hi - pos) + sorted_vals[hi] * (pos - lo)


def _round(v, nd=4):
    return None if v is None else round(float(v), nd)


def profile_column(records, col, ctype) -> dict:
    values = [r[col] for r in records]
    present = [v for v in values if v != ""]
    base = {
        "name": col, "type": ctype, "count": len(present),
        "missing": len(values) - len(present),
        "missing_pct": _round(100 * (len(values) - len(present)) / max(len(values), 1), 2),
        "unique": len(set(present)),
    }
    if ctype == "numeric":
        nums = sorted(numeric_values(records, col))
        if nums:
            q1, med, q3 = _quantile(nums, .25), _quantile(nums, .5), _quantile(nums, .75)
            iqr = q3 - q1
            base.update({
                "mean": _round(statistics.fmean(nums)), "median": _round(med),
                "std": _round(statistics.pstdev(nums)) if len(nums) > 1 else 0,
                "min": _round(nums[0]), "max": _round(nums[-1]),
                "q1": _round(q1), "q3": _round(q3), "sum": _round(sum(nums)),
                "outliers": sum(1 for v in nums if v < q1 - 1.5 * iqr or v > q3 + 1.5 * iqr),
            })
    elif ctype == "date":
        dates = sorted(d for d in (_parse_date(v) for v in present) if d)
        if dates:
            base.update({"min": dates[0].date().isoformat(),
                         "max": dates[-1].date().isoformat(),
                         "span_days": (dates[-1] - dates[0]).days})
    else:
        top = Counter(present).most_common(8)
        base["top_values"] = [{"value": v, "count": c,
                               "pct": _round(100 * c / max(len(present), 1), 2)}
                              for v, c in top]
    return base


def pearson(xs, ys):
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    if len(pairs) < 3:
        return None
    mx = statistics.fmean(p[0] for p in pairs)
    my = statistics.fmean(p[1] for p in pairs)
    num = sum((x - mx) * (y - my) for x, y in pairs)
    den = math.sqrt(sum((x - mx) ** 2 for x, _ in pairs) *
                    sum((y - my) ** 2 for _, y in pairs))
    return _round(num / den) if den else None


def correlations(columns, records, types):
    numeric = [c for c in columns if types[c] == "numeric"]
    series = {c: [(_clean_number(r[c]) if r[c] != "" else None) for r in records]
              for c in numeric}
    matrix, pairs = {}, []
    for a in numeric:
        matrix[a] = {}
        for b in numeric:
            r = 1.0 if a == b else pearson(series[a], series[b])
            matrix[a][b] = r
            if a < b and r is not None:
                pairs.append({"a": a, "b": b, "r": r})
    pairs.sort(key=lambda p: abs(p["r"]), reverse=True)
    return {"columns": numeric, "matrix": matrix, "strongest": pairs[:10]}


def histogram(records, col, bins=12):
    nums = numeric_values(records, col)
    if not nums:
        return {"column": col, "bins": []}
    lo, hi = min(nums), max(nums)
    if lo == hi:
        return {"column": col, "bins": [{"from": lo, "to": hi, "count": len(nums)}]}
    width = (hi - lo) / bins
    counts = [0] * bins
    for v in nums:
        counts[min(int((v - lo) / width), bins - 1)] += 1
    return {"column": col, "bins": [
        {"from": _round(lo + i * width, 2), "to": _round(lo + (i + 1) * width, 2),
         "count": counts[i]} for i in range(bins)]}


def group_aggregate(records, group_col, value_col=None, agg="sum", limit=10):
    groups: dict[str, list[float]] = defaultdict(list)
    counts: Counter = Counter()
    for r in records:
        key = r[group_col] or "(فارغ)"
        counts[key] += 1
        if value_col:
            v = _clean_number(r[value_col]) if r[value_col] != "" else None
            if v is not None:
                groups[key].append(v)
    out = []
    for key, cnt in counts.items():
        vals = groups.get(key, [])
        if value_col and vals:
            value = {"sum": sum(vals), "mean": statistics.fmean(vals),
                     "max": max(vals), "min": min(vals),
                     "count": len(vals)}[agg]
        else:
            value = cnt
        out.append({"label": key, "value": _round(value, 2), "count": cnt})
    out.sort(key=lambda x: x["value"], reverse=True)
    return out[:limit]


def time_series(records, date_col, value_col=None):
    buckets: dict[str, list[float]] = defaultdict(list)
    counts: Counter = Counter()
    for r in records:
        d = _parse_date(r[date_col]) if r[date_col] else None
        if not d:
            continue
        key = d.strftime("%Y-%m")
        counts[key] += 1
        if value_col and r[value_col] != "":
            v = _clean_number(r[value_col])
            if v is not None:
                buckets[key].append(v)
    points = []
    for key in sorted(counts):
        vals = buckets.get(key, [])
        points.append({"label": key, "count": counts[key],
                       "value": _round(sum(vals), 2) if vals else counts[key]})
    return points


def linear_forecast(points, horizon=6):
    """Least-squares trend + forecast for a monthly series."""
    ys = [p["value"] for p in points]
    n = len(ys)
    if n < 3:
        return None
    xs = list(range(n))
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    den = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den if den else 0
    intercept = my - slope * mx
    fitted = [intercept + slope * x for x in xs]
    ss_res = sum((y - f) ** 2 for y, f in zip(ys, fitted))
    ss_tot = sum((y - my) ** 2 for y in ys)
    r2 = 1 - ss_res / ss_tot if ss_tot else 0
    last = datetime.strptime(points[-1]["label"], "%Y-%m")
    future = []
    for i in range(1, horizon + 1):
        month = last.month + i
        year = last.year + (month - 1) // 12
        month = (month - 1) % 12 + 1
        future.append({"label": f"{year:04d}-{month:02d}",
                       "value": _round(intercept + slope * (n - 1 + i), 2)})
    direction = "صاعد 📈" if slope > 0 else ("هابط 📉" if slope < 0 else "مستقر ➖")
    return {"slope_per_month": _round(slope, 2), "r2": _round(r2, 3),
            "direction": direction, "fitted": [_round(f, 2) for f in fitted],
            "forecast": future}


def detect_anomalies(columns, records, types, limit=20):
    anomalies = []
    for col in columns:
        if types[col] != "numeric":
            continue
        nums = sorted(numeric_values(records, col))
        if len(nums) < 8:
            continue
        q1, q3 = _quantile(nums, .25), _quantile(nums, .75)
        iqr = q3 - q1
        if iqr == 0:
            continue
        lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        mean, std = statistics.fmean(nums), statistics.pstdev(nums) or 1
        for idx, r in enumerate(records):
            v = _clean_number(r[col]) if r[col] != "" else None
            if v is not None and (v < lo or v > hi):
                anomalies.append({
                    "row": idx + 1, "column": col, "value": _round(v, 2),
                    "z_score": _round((v - mean) / std, 2),
                    "expected_range": [_round(lo, 2), _round(hi, 2)],
                    "record": {k: r[k] for k in columns[:6]},
                })
    anomalies.sort(key=lambda a: abs(a["z_score"]), reverse=True)
    return anomalies[:limit]


def quality_score(profiles, n_rows):
    if not profiles or n_rows == 0:
        return 0
    missing = statistics.fmean(p["missing_pct"] for p in profiles)
    dupes = 0  # computed by caller if needed
    score = 100 - missing * 1.2 - dupes
    return max(0, min(100, round(score)))


def generate_insights(columns, records, types, profiles, corr, anomalies, forecast, ts_col, val_col):
    insights = []
    n = len(records)
    insights.append(f"📊 البيانات فيها {n:,} صف و{len(columns)} عمود.")
    for p in profiles:
        if p["missing_pct"] >= 10:
            insights.append(f"⚠️ عمود «{p['name']}» ناقص {p['missing_pct']}% من قيمه — راجعه قبل أي قرار.")
        if p["type"] == "numeric" and p.get("outliers"):
            insights.append(f"🔎 عمود «{p['name']}» فيه {p['outliers']} قيمة شاذة (متوسطه {p['mean']} ووسيطه {p['median']}).")
        if p["type"] == "categorical" and p.get("top_values"):
            top = p["top_values"][0]
            if top["pct"] >= 40:
                insights.append(f"🏆 «{top['value']}» يهيمن على عمود «{p['name']}» بنسبة {top['pct']}%.")
    for pair in corr["strongest"][:3]:
        if abs(pair["r"]) >= 0.5:
            kind = "طردي قوي" if pair["r"] > 0 else "عكسي قوي"
            insights.append(f"🔗 ارتباط {kind} ({pair['r']}) بين «{pair['a']}» و«{pair['b']}».")
    if anomalies:
        insights.append(f"🚨 رصدنا {len(anomalies)} قيمة شاذة تستحق المراجعة، أبرزها في عمود «{anomalies[0]['column']}» بقيمة {anomalies[0]['value']}.")
    if forecast and val_col:
        insights.append(f"🔮 اتجاه «{val_col}» {forecast['direction']} بمقدار {forecast['slope_per_month']} شهرياً (دقة النموذج R²={forecast['r2']})، والمتوقع الشهر القادم ≈ {forecast['forecast'][0]['value']}.")
    # best category by value
    cats = [c for c in columns if types[c] == "categorical"]
    nums = [c for c in columns if types[c] == "numeric"]
    if cats and nums:
        agg = group_aggregate(records, cats[0], nums[0], "sum", 3)
        if agg:
            insights.append(f"💰 أعلى «{cats[0]}» من حيث مجموع «{nums[0]}» هو «{agg[0]['label']}» بقيمة {agg[0]['value']:,}.")
    return insights


def analyze(columns, records) -> dict:
    types = infer_types(columns, records)
    profiles = [profile_column(records, c, types[c]) for c in columns]
    corr = correlations(columns, records, types)
    anomalies = detect_anomalies(columns, records, types)
    numeric = [c for c in columns if types[c] == "numeric"]
    cats = [c for c in columns if types[c] == "categorical"]
    dates = [c for c in columns if types[c] == "date"]
    ts, forecast = [], None
    if dates:
        ts = time_series(records, dates[0], numeric[0] if numeric else None)
        forecast = linear_forecast(ts)
    seen, dupes = set(), 0
    for r in records:
        key = tuple(r[c] for c in columns)
        if key in seen:
            dupes += 1
        seen.add(key)
    missing_cells = sum(p["missing"] for p in profiles)
    total_cells = max(len(records) * len(columns), 1)
    score = max(0, min(100, round(100 - 120 * missing_cells / total_cells
                                  - 30 * dupes / max(len(records), 1))))
    charts = {
        "histogram": histogram(records, numeric[0]) if numeric else None,
        "bar": ({"group": cats[0], "value": numeric[0] if numeric else None,
                 "data": group_aggregate(records, cats[0], numeric[0] if numeric else None)}
                if cats else None),
        "timeseries": ({"date": dates[0], "value": numeric[0] if numeric else None,
                        "data": ts} if dates else None),
        "scatter": None,
    }
    if corr["strongest"]:
        pair = corr["strongest"][0]
        pts = []
        for r in records[:800]:
            x = _clean_number(r[pair["a"]]) if r[pair["a"]] != "" else None
            y = _clean_number(r[pair["b"]]) if r[pair["b"]] != "" else None
            if x is not None and y is not None:
                pts.append([_round(x, 2), _round(y, 2)])
        charts["scatter"] = {"x": pair["a"], "y": pair["b"], "r": pair["r"], "points": pts}
    return {
        "rows": len(records), "columns": columns, "types": types,
        "profiles": profiles, "correlations": corr, "anomalies": anomalies,
        "forecast": forecast, "charts": charts,
        "quality": {"score": score, "duplicate_rows": dupes,
                    "missing_cells": missing_cells,
                    "missing_pct": _round(100 * missing_cells / total_cells, 2)},
        "insights": generate_insights(columns, records, types, profiles, corr,
                                      anomalies, forecast,
                                      dates[0] if dates else None,
                                      numeric[0] if numeric else None),
        "preview": records[:15],
    }


# ---------------------------------------------------------------- NL query
def _match_column(question: str, columns, types, wanted=None):
    q = question.lower()
    best, best_score = None, 0
    for col in columns:
        if wanted and types[col] != wanted:
            continue
        score = 0
        name = col.lower()
        if name in q:
            score += 10 + len(name)
        for token in re.split(r"[_\s\-]+", name):
            if len(token) > 2 and token in q:
                score += 4
        for ar, variants in SYNONYMS.items():
            if ar in q and any(v.lower() in name or name in v.lower() for v in variants):
                score += 6
        if score > best_score:
            best, best_score = col, score
    return best if best_score else None


def answer_question(question, columns, records) -> dict:
    """Rule-based Arabic/English question answering over the dataset."""
    types = infer_types(columns, records)
    q = question.strip().lower()
    numeric = [c for c in columns if types[c] == "numeric"]
    cats = [c for c in columns if types[c] == "categorical"]
    dates = [c for c in columns if types[c] == "date"]
    num_col = _match_column(q, columns, types, "numeric") or (numeric[0] if numeric else None)
    cat_col = _match_column(q, columns, types, "categorical") or (cats[0] if cats else None)

    def reply(text, data=None):
        return {"question": question, "answer": text, "data": data}

    if any(w in q for w in ("شاذ", "anomal", "outlier", "غريب")):
        anoms = detect_anomalies(columns, records, types, 10)
        if not anoms:
            return reply("ما لقينا قيم شاذة واضحة بالبيانات ✅")
        a = anoms[0]
        return reply(f"لقينا {len(anoms)} قيمة شاذة. أبرزها: عمود «{a['column']}» "
                     f"قيمة {a['value']} بالصف {a['row']} (z={a['z_score']}).", anoms)
    if any(w in q for w in ("ارتباط", "علاقة", "correlat", "relation")):
        corr = correlations(columns, records, types)
        if not corr["strongest"]:
            return reply("ما في أعمدة رقمية كفاية لحساب الارتباط.")
        p = corr["strongest"][0]
        return reply(f"أقوى ارتباط بين «{p['a']}» و«{p['b']}» وقيمته {p['r']} "
                     f"({'طردي' if p['r'] > 0 else 'عكسي'}).", corr["strongest"][:5])
    if any(w in q for w in ("توقع", "تنبؤ", "forecast", "predict", "قادم", "next")):
        if not dates or not num_col:
            return reply("التوقع يحتاج عمود تاريخ وعمود رقمي بالبيانات.")
        fc = linear_forecast(time_series(records, dates[0], num_col))
        if not fc:
            return reply("البيانات الزمنية قصيرة جداً للتوقع (نحتاج 3 شهور على الأقل).")
        return reply(f"اتجاه «{num_col}» {fc['direction']}، والمتوقع الشهر القادم "
                     f"≈ {fc['forecast'][0]['value']:,} (R²={fc['r2']}).", fc["forecast"])
    if any(w in q for w in ("أعلى", "اكبر", "أكبر", "top", "highest", "best", "أفضل", "افضل")) and cat_col:
        agg = group_aggregate(records, cat_col, num_col, "sum", 5)
        if agg:
            return reply(f"الأعلى في «{cat_col}» من حيث مجموع «{num_col}» هو "
                         f"«{agg[0]['label']}» بقيمة {agg[0]['value']:,}.", agg)
    if any(w in q for w in ("أقل", "اقل", "lowest", "worst", "أدنى")) and cat_col:
        agg = group_aggregate(records, cat_col, num_col, "sum", 50)
        if agg:
            last = agg[-1]
            return reply(f"الأقل في «{cat_col}» من حيث مجموع «{num_col}» هو "
                         f"«{last['label']}» بقيمة {last['value']:,}.", agg[-5:])
    if any(w in q for w in ("متوسط", "average", "mean")) and num_col:
        vals = numeric_values(records, num_col)
        return reply(f"متوسط «{num_col}» = {statistics.fmean(vals):,.2f} "
                     f"(الوسيط {statistics.median(vals):,.2f}، من {len(vals)} قيمة).")
    if any(w in q for w in ("مجموع", "اجمالي", "إجمالي", "total", "sum")) and num_col:
        vals = numeric_values(records, num_col)
        return reply(f"مجموع «{num_col}» = {sum(vals):,.2f}.")
    if any(w in q for w in ("كم", "عدد", "count", "how many")):
        if cat_col and any(w in q for w in ("لكل", "per", "by", "حسب")):
            agg = group_aggregate(records, cat_col, None, "count", 10)
            return reply(f"عدد الصفوف حسب «{cat_col}»:", agg)
        return reply(f"البيانات فيها {len(records):,} صف و{len(columns)} عمود: "
                     + "، ".join(columns))
    if any(w in q for w in ("حسب", "per", "by ", "لكل")) and cat_col and num_col:
        agg = group_aggregate(records, cat_col, num_col, "sum", 10)
        return reply(f"مجموع «{num_col}» حسب «{cat_col}»:", agg)
    # fallback: summary
    result = analyze(columns, records)
    return reply("هاي أهم الرؤى من بياناتك:\n" + "\n".join(result["insights"][:5]),
                 result["insights"][:5])


def sample_dataset():
    """Deterministic Arabic e-commerce sample (no randomness at runtime)."""
    import random
    rng = random.Random(42)
    cities = ["غزة", "رام الله", "نابلس", "الخليل", "جنين", "بيت لحم"]
    products = [("هاتف ذكي", 900), ("لابتوب", 2400), ("سماعات", 180),
                ("ساعة ذكية", 450), ("تابلت", 1100), ("كاميرا", 1600)]
    channels = ["الموقع", "التطبيق", "المتجر"]
    columns = ["التاريخ", "المدينة", "المنتج", "قناة_البيع", "الكمية", "السعر", "المبيعات", "الربح"]
    records = []
    start = datetime(2025, 1, 1)
    for i in range(240):
        day = start + timedelta(days=int(i * 1.5))
        product, base_price = products[rng.randrange(len(products))]
        qty = rng.randint(1, 12)
        price = round(base_price * rng.uniform(0.85, 1.2), 2)
        sales = round(qty * price, 2)
        margin = rng.uniform(0.12, 0.38)
        records.append({
            "التاريخ": day.date().isoformat(),
            "المدينة": cities[rng.randrange(len(cities))],
            "المنتج": product,
            "قناة_البيع": channels[rng.randrange(len(channels))],
            "الكمية": str(qty), "السعر": str(price),
            "المبيعات": str(sales), "الربح": str(round(sales * margin, 2)),
        })
    # a couple of deliberate anomalies + missing values for the demo
    records[37]["المبيعات"] = "98500"
    records[150]["الكمية"] = "240"
    records[88]["المدينة"] = ""
    return columns, records


def build_report(columns, records, fmt="md") -> str:
    result = analyze(columns, records)
    lines = ["# تقرير InsightAI — محلل البيانات العربي", "",
             f"- الصفوف: {result['rows']:,} | الأعمدة: {len(columns)} | "
             f"جودة البيانات: {result['quality']['score']}/100", "",
             "## أهم الرؤى", ""]
    lines += [f"- {i}" for i in result["insights"]]
    lines += ["", "## ملخص الأعمدة", "",
              "| العمود | النوع | مفقود% | فريد | متوسط | أدنى | أعلى |",
              "|---|---|---|---|---|---|---|"]
    for p in result["profiles"]:
        lines.append(f"| {p['name']} | {p['type']} | {p['missing_pct']} | {p['unique']} | "
                     f"{p.get('mean', '—')} | {p.get('min', '—')} | {p.get('max', '—')} |")
    if result["correlations"]["strongest"]:
        lines += ["", "## أقوى الارتباطات", ""]
        lines += [f"- {p['a']} ↔ {p['b']}: {p['r']}"
                  for p in result["correlations"]["strongest"][:5]]
    if result["forecast"]:
        fc = result["forecast"]
        lines += ["", "## التوقع", "",
                  f"الاتجاه {fc['direction']} — توقعات الأشهر القادمة: " +
                  "، ".join(f"{f['label']}: {f['value']}" for f in fc["forecast"])]
    md = "\n".join(lines)
    if fmt == "md":
        return md
    body = md.replace("&", "&amp;").replace("<", "&lt;")
    return ("<!doctype html><html lang='ar' dir='rtl'><meta charset='utf-8'>"
            "<title>تقرير InsightAI</title>"
            "<style>body{font-family:system-ui;max-width:900px;margin:40px auto;"
            "padding:0 20px;line-height:1.9}pre{white-space:pre-wrap}</style>"
            f"<pre>{body}</pre></html>")
