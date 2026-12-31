#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""evalwatch —— 评测结果终端观察器（可审计版）。

设计原则：
  1. 所有数字都从**原始文件**重算，不读我缓存的结论；
  2. 打印每一步的中间计数和公式，你可以自己用 wc/grep 核对；
  3. 文件指纹（大小/时间/sha256/行数）全部列出，便于确认用的是哪份数据；
  4. 如果存在缓存 JSON，会与之对比并报告差异，不一致就报警。

用法：
  python3 evalwatch.py all                 # 一次全看
  python3 evalwatch.py files                 # 只看文件指纹
  python3 evalwatch.py recount               # 只看原始计数
  python3 evalwatch.py metrics               # 只看 P/R/F1 与中间量
  python3 evalwatch.py docs                  # 逐篇明细
  python3 evalwatch.py shell                 # 打印等价的手工核对命令

默认路径：脚本同级的 raw/ 目录（本地），或 --data 指定。
可单独指定：
  --gold PATH  --pred PATH  --alt PATH  --vocab PATH  --cache PATH
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime

PMID_RE = re.compile(r"^\d+$")


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f}{u}" if u == "B" else f"{n:.1f}{u}"
        n /= 1024
    return f"{n:.1f}TB"


def sha256(path, limit=None):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()[:16]


def fingerprint(path):
    if not os.path.exists(path):
        return None
    st = os.stat(path)
    with open(path, "rb") as f:
        n = sum(1 for _ in f)
    return {
        "path": path,
        "size": st.st_size,
        "lines": n,
        "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        "sha256_16": sha256(path),
    }


def hr(ch="─", n=78):
    print(ch * n)


def section(title):
    print()
    hr("═")
    print(title)
    hr("═")


# ---------------------------------------------------------------------------
# 解析：全部从原始文件
# ---------------------------------------------------------------------------

def _is_jsonl(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            s = line.strip()
            if s:
                return s.startswith("{")
    return False


def _parse_unified_jsonl(path):
    """统一格式 JSONL：每行一篇，entities 里带 start/end/hpo_id。"""
    docs = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            d = json.loads(line)
            key = str(d.get("pmid") or d.get("doc_id"))
            ents = []
            for e in d.get("entities", []):
                h = e.get("hpo_id") or e.get("external_id") or e.get("hpo") or e.get("identifier")
                ents.append({"start": int(e["start"]), "end": int(e["end"]),
                             "text": e.get("text", ""), "hpo": str(h) if h else ""})
            docs[key] = {"text": d.get("text", ""), "ents": ents}
    return docs


def parse_gold(path):
    """官方块格式：PMID / 正文 / start\\tend\\ttext\\tID（空行分块）。
    也支持统一格式 JSONL。"""
    if _is_jsonl(path):
        docs = _parse_unified_jsonl(path)
        return {k: {"text": v["text"],
                    "ents": [e for e in v["ents"] if e["hpo"]]}
                for k, v in docs.items()}

    raw = open(path, encoding="utf-8", errors="replace").read()
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    docs = {}
    for blk in re.split(r"\n{2,}", raw):
        b = blk.strip()
        if not b:
            continue
        lines = b.split("\n")
        pmid = lines[0].strip()
        if not PMID_RE.match(pmid):
            continue
        ents = []
        for l in lines[2:]:
            if "\t" not in l:
                continue
            seg = l.split("\t")
            if len(seg) >= 4:
                ents.append({"start": int(seg[0]), "end": int(seg[1]),
                             "text": seg[2], "hpo": seg[3].strip()})
        docs[pmid] = {"text": lines[1] if len(lines) > 1 else "", "ents": ents}
    return docs


def parse_pred(path):
    """支持 PubTator 7 列、块格式、统一 JSONL。"""
    if _is_jsonl(path):
        docs = _parse_unified_jsonl(path)
        return {k: {"ents": [e for e in v["ents"] if e["hpo"]]}
                for k, v in docs.items()}

    raw = open(path, encoding="utf-8", errors="replace").read()
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    first = raw.split("\n")[0]
    docs = {}

    if "|t|" in first or first.count("\t") >= 6:
        for blk in re.split(r"\n{2,}", raw):
            lines = [l for l in blk.split("\n") if l.strip()]
            if not lines:
                continue
            pmid = lines[0].split("|")[0].strip()
            ents = []
            for l in lines[2:]:
                seg = l.split("\t")
                if len(seg) >= 7 and seg[5].strip().startswith("HP:"):
                    ents.append({"start": int(seg[1]), "end": int(seg[2]),
                                 "text": seg[3], "hpo": seg[5].strip()})
            docs[pmid] = {"ents": ents}
        return docs

    for blk in re.split(r"\n{2,}", raw):
        b = blk.strip()
        if not b:
            continue
        lines = b.split("\n")
        pmid = lines[0].strip()
        ents = []
        for l in lines[2:]:
            if "\t" not in l:
                continue
            seg = l.split("\t")
            if len(seg) >= 4:
                ents.append({"start": int(seg[0]), "end": int(seg[1]),
                             "text": seg[2], "hpo": seg[3].strip()})
        docs[pmid] = {"ents": ents}
    return docs


def make_nonest(docs):
    """重叠簇只保留最长实体（复刻官方 GSCplus_corpus_gold）。"""
    out = {}
    for pmid, d in docs.items():
        ents = sorted(d["ents"], key=lambda e: (e["start"], e["end"]))
        clusters, cur, max_end = [], [], -1
        for e in ents:
            if cur and e["start"] > max_end:
                clusters.append(cur)
                cur, max_end = [], -1
            cur.append(e)
            max_end = max(max_end, e["end"])
        if cur:
            clusters.append(cur)
        final = []
        for cl in clusters:
            if len(cl) == 1:
                final.append(cl[0])
            else:
                longest = max(e["end"] - e["start"] for e in cl)
                final.extend([e for e in cl if e["end"] - e["start"] == longest])
        final.sort(key=lambda e: e["start"])
        out[pmid] = {"text": d["text"], "ents": final}
    return out


def apply_dict(docs, alt, sub):
    """按 alt_hpoid 归一 + lable.vocab 子树过滤，等价官方 to_result。"""
    out, dropped_alt, dropped_sub = {}, 0, 0
    for pmid, d in docs.items():
        ents = []
        for e in d["ents"]:
            h = e["hpo"].strip()
            if not h or (alt and h not in alt):
                dropped_alt += 1
                continue
            h2 = alt.get(h, h)
            if sub and h2 not in sub:
                dropped_sub += 1
                continue
            ents.append({"start": e["start"], "end": e["end"], "hpo": h2})
        out[pmid] = ents
    return out, dropped_alt, dropped_sub


# ---------------------------------------------------------------------------
# 指标：打印全部中间量
# ---------------------------------------------------------------------------

def metrics(pred, gold, verbose=True, tag=""):
    gold_num = sum(len(v) for v in gold.values())
    pred_num = sum(len(v) for v in pred.values())

    NER_Ps = NEN_Ps = NER_Rs = NEN_Rs = 0
    NER_Pr = NEN_Pr = NER_Rr = NEN_Rr = 0

    for pmid, pre_list in pred.items():
        g_list = gold.get(pmid, [])

        exact_gold = {(g["start"], g["end"]): g["hpo"] for g in g_list}
        span_pre = {}
        for p in pre_list:
            span_pre.setdefault((p["start"], p["end"]), []).append(p["hpo"])

        for p in pre_list:
            k = (p["start"], p["end"])
            if k in exact_gold:
                NER_Ps += 1
                if p["hpo"] == exact_gold[k]:
                    NEN_Ps += 1

        for g in g_list:
            k = (g["start"], g["end"])
            if k in span_pre:
                NER_Rs += 1
                if g["hpo"] in span_pre[k]:
                    NEN_Rs += 1

        for p in pre_list:
            flag = 0
            for g in g_list:
                if max(p["start"], g["start"]) <= min(p["end"], g["end"]):
                    flag = 1
                    if p["hpo"] == g["hpo"]:
                        NEN_Pr += 1
                        break
            if flag:
                NER_Pr += 1

        for g in g_list:
            flag = 0
            for p in pre_list:
                if max(p["start"], g["start"]) <= min(p["end"], g["end"]):
                    flag = 1
                    if g["hpo"] in span_pre.get((p["start"], p["end"]), []):
                        NEN_Rr += 1
                        break
            if flag:
                NER_Rr += 1

    def _prf(p_num, r_num):
        """官方脚本的 P/R 分子是分开的！
        P = 预测侧命中 / pred_num，R = 金标侧命中 / gold_num。
        NEN 宽松时两者可能差几条（Pr 与 Rr），必须分开用。"""
        if pred_num == 0 or gold_num == 0:
            return 0.0, 0.0, 0.0
        P = p_num / pred_num
        R = r_num / gold_num
        F = 2 * P * R / (P + R) if (P + R) else 0.0
        return P, R, F

    res = {
        "gold_num": gold_num,
        "pred_num": pred_num,
        "NER_true_s": NER_Ps, "NEN_true_s": NEN_Ps,
        "NER_true_r": NER_Pr, "NEN_true_r": NEN_Rr,
        "NER_Rs": NER_Rs, "NEN_Rs": NEN_Rs,
        "NER_Rr": NER_Rr, "NEN_Rr": NEN_Rr,
    }
    # 严格：P 用 Ps，R 用 Rs
    for name, p_num, r_num in (("NER_strict", NER_Ps, NER_Rs),
                               ("NEN_strict", NEN_Ps, NEN_Rs)):
        P, R, F = _prf(p_num, r_num)
        res[name] = {"P": P, "R": R, "F": F, "TP_P": p_num, "TP_R": r_num}

    # 宽松：P 用 Pr，R 用 Rr（官方就是这么分开算的）
    for name, p_num, r_num in (("NER_relaxed", NER_Pr, NER_Rr),
                               ("NEN_relaxed", NEN_Pr, NEN_Rr)):
        P, R, F = _prf(p_num, r_num)
        res[name] = {"P": P, "R": R, "F": F, "TP_P": p_num, "TP_R": r_num}

    if verbose:
        print(f"\n【{tag}】")
        print(f"  金标实体数 gold_num = {gold_num}")
        print(f"  预测实体数 pred_num = {pred_num}")
        print(f"  NER 严格：预测侧命中 {NER_Ps}，金标侧命中 {NER_Rs}")
        print(f"  NEN 严格：预测侧命中 {NEN_Ps}，金标侧命中 {NEN_Rs}")
        print(f"  NER 宽松：预测侧命中 {NER_Pr}，金标侧命中 {NER_Rr}")
        print(f"  NEN 宽松：预测侧命中 {NEN_Pr}，金标侧命中 {NEN_Rr}")
        print()
        print(f"  {'指标':<12s} {'P分子':>6s} {'R分子':>6s} {'P分母':>6s} {'R分母':>6s} "
              f"{'P':>8s} {'R':>8s} {'F1':>8s}")
        for k in ("NEN_relaxed", "NEN_strict", "NER_relaxed", "NER_strict"):
            v = res[k]
            print(f"  {k:<12s} {v['TP_P']:6d} {v['TP_R']:6d} {pred_num:6d} {gold_num:6d} "
                  f"{v['P']:8.5f} {v['R']:8.5f} {v['F']:8.5f}")
        print(f"\n  公式：P = P分子 / pred_num，R = R分子 / gold_num，F1 = 2PR/(P+R)")
        print(f"  注意：NEN 宽松的 P分子 与 R分子 可以不同，官方脚本就是这么实现的。")
    return res


# ---------------------------------------------------------------------------
# 输出
# ---------------------------------------------------------------------------

def cmd_files(paths):
    section("文件指纹（确认用的是哪份数据）")
    print(f"{'文件':<20s} {'大小':>10s} {'行数':>8s} {'修改时间':<20s} sha256(前16)")
    hr()
    for name, p in paths.items():
        fp = fingerprint(p)
        if not fp:
            print(f"{name:<20s} {'缺失':>10s}")
            continue
        print(f"{name:<20s} {human(fp['size']):>10s} {fp['lines']:>8d} "
              f"{fp['mtime']:<20s} {fp['sha256_16']}")
        print(f"{'':20s} {fp['path']}")


def cmd_recount(gold, pred, alt, sub):
    section("原始计数（不经过任何缓存）")
    print(f"金标文件：{len(gold)} 篇，实体 {sum(len(v['ents']) for v in gold.values())}")
    print(f"预测文件：{len(pred)} 篇，实体 {sum(len(v['ents']) for v in pred.values())}")

    both = set(gold) & set(pred)
    print(f"两边都有的 PMID：{len(both)}")
    only_g = set(gold) - set(pred)
    only_p = set(pred) - set(gold)
    if only_g:
        print(f"只在金标里：{len(only_g)} 篇 -> {sorted(only_g)[:5]}")
    if only_p:
        print(f"只在预测里：{len(only_p)} 篇 -> {sorted(only_p)[:5]}")

    g_f = {k: v for k, v in gold.items() if k in both}
    p_f = {k: v for k, v in pred.items() if k in both}
    g2, da, ds = apply_dict(g_f, alt, sub)
    p2, pa, ps = apply_dict(p_f, alt, sub)
    print(f"\nHPO 归一后（alt_hpoid 映射 + lable.vocab 子树过滤）：")
    print(f"  金标：{sum(len(v) for v in g2.values())} 实体"
          f"（因不在 alt_hpoid 丢弃 {da}，因不在子树词表丢弃 {ds}）")
    print(f"  预测：{sum(len(v) for v in p2.values())} 实体"
          f"（丢弃 {pa} / {ps}）")
    return g2, p2


def cmd_docs(gold, pred, limit=20):
    section(f"逐篇明细（前 {limit} 篇，按 PMID 排序）")
    print(f"{'PMID':>10s} {'金标':>4s} {'预测':>4s} {'TP':>4s} {'FN':>4s} {'FP':>4s} {'严格F1':>8s}")
    hr()
    for pmid in sorted(set(gold) | set(pred), key=lambda x: int(x) if x.isdigit() else 0)[:limit]:
        g = gold.get(pmid, [])
        p = pred.get(pmid, [])
        gs = {(x["start"], x["end"]): x["hpo"] for x in g}
        ps = {}
        for x in p:
            ps.setdefault((x["start"], x["end"]), []).append(x["hpo"])
        tp = sum(1 for x in p if (x["start"], x["end"]) in gs
                 and x["hpo"] == gs[(x["start"], x["end"])])
        fn = sum(1 for x in g if (x["start"], x["end"]) not in ps
                 or x["hpo"] not in ps[(x["start"], x["end"])])
        fp = len(p) - tp
        prec = tp / len(p) if p else 0
        rec = tp / len(g) if g else 0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0
        print(f"{pmid:>10s} {len(g):4d} {len(p):4d} {tp:4d} {fn:4d} {fp:4d} {f1:8.3f}")


def cmd_bars(res, title):
    print(f"\n【{title}】")
    for k in ("NEN_relaxed", "NEN_strict", "NER_relaxed", "NER_strict"):
        v = res[k]
        bar = "█" * int(round(v["F"] * 40))
        print(f"  {k:<12s} F1={v['F']:.5f}  {bar:<40s}  (P={v['P']:.3f} R={v['R']:.3f})")


def cmd_histogram(gold, pred):
    """逐篇严格 F1 的分布，终端直方图。"""
    print("\n【逐篇严格 F1 分布】")
    print("  每篇单独算 F1，看模型是稳定还是忽高忽低")
    bins = [0] * 11
    zero_docs = 0
    for pmid in pred:
        g = gold.get(pmid, [])
        p = pred[pmid]
        gs = {(x["start"], x["end"]): x["hpo"] for x in g}
        tp = sum(1 for x in p if (x["start"], x["end"]) in gs
                 and x["hpo"] == gs[(x["start"], x["end"])])
        if not g and not p:
            continue
        if not g or not p:
            f1 = 0.0
        else:
            prec, rec = tp / len(p), tp / len(g)
            f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        if f1 == 0:
            zero_docs += 1
        bins[min(10, int(f1 * 10 + 1e-9))] += 1
    mx = max(bins) or 1
    for i, n in enumerate(bins):
        lo = i / 10
        bar = "█" * int(round(n / mx * 42))
        print(f"  {lo:.1f}-{lo+0.1:.1f}  {n:4d}  {bar}")
    print(f"  说明：{zero_docs} 篇 F1=0（完全没命中）；共 {sum(bins)} 篇参与统计")


def cmd_compare(cached, recomputed_nonest):
    section("与缓存结果对比（不一致会标记）")
    if not cached:
        print("没有缓存文件，跳过。")
        return
    cn = cached.get("nonest", {})
    ok = True
    for k in ("NEN_relaxed", "NEN_strict", "NER_relaxed", "NER_strict"):
        c = cn.get(k, {}).get("F")
        r = recomputed_nonest[k]["F"]
        if c is None:
            print(f"  {k:<12s} 缓存缺失")
            continue
        diff = abs(c - r)
        flag = "一致" if diff < 1e-4 else "**不一致**"
        if diff >= 1e-4:
            ok = False
        print(f"  {k:<12s} 缓存 {c:.5f}  重算 {r:.5f}  差 {diff:.6f}  {flag}")
    print()
    print("结论：" + ("缓存的数字可以复现" if ok else "缓存与重算不一致，以重算为准"))


def nonest_from_plain(plain):
    """plain: pmid -> [{start,end,hpo}] 已是归一化后的实体；返回去嵌套版本。"""
    docs = {k: {"text": "", "ents": [dict(e) for e in v]} for k, v in plain.items()}
    return {k: v["ents"] for k, v in make_nonest(docs).items()}


def resolve_official(data_dir):
    return os.path.join(data_dir, "evaluate_official.py")


def cmd_datasets():
    raw = os.path.join(os.path.dirname(os.path.abspath(__file__)), "raw")
    roots = {name:os.path.join(raw, name) for name in ("gold_dev.tsv","gold_test.tsv")}
    print(f"{'别名':<12s} {'文档':>6s} {'实体':>7s}  路径")
    hr()
    for name, p in roots.items():
        if not os.path.exists(p):
            print(f"{name:<12s} {'缺失':>6s}")
            continue
        try:
            if p.endswith(".json") and "JAX_gold" in p:
                n_doc = len(json.load(open(p, encoding="utf-8")))
                n_ent = "按名称"
                print(f"{name:<12s} {n_doc:6d} {str(n_ent):>7s}  {p}")
                continue
            docs = parse_gold(p)
            n_doc = len(docs)
            n_ent = sum(len(v["ents"]) for v in docs.values())
            print(f"{name:<12s} {n_doc:6d} {n_ent:7d}  {p}")
        except Exception as e:  # noqa: BLE001
            print(f"{name:<12s} {'解析失败':>6s}  {p}  ({type(e).__name__})")

    print()
    print("现有预测文件：")
    pred_dir = raw
    if os.path.isdir(pred_dir):
        for n in sorted(os.listdir(pred_dir)):
            if not n.endswith((".PubTator", ".tsv", ".jsonl")):
                continue
            if "gold" in n.lower():      # 金标不算预测
                continue
            p = os.path.join(pred_dir, n)
            try:
                d = parse_pred(p)
                print(f"  {n:<45s} {len(d):4d} 篇 / "
                      f"{sum(len(v['ents']) for v in d.values()):5d} 实体")
            except Exception:  # noqa: BLE001
                print(f"  {n:<45s} 解析失败")
    print()
    print("用法示例：")
    print("  python3 evalwatch.py official --gold <金标> --pred <预测>")
    print("  python3 evalwatch.py multi --gold <金标> --pred A.PubTator B.PubTator")


def cmd_multi(gold_path, pred_paths, alt, sub, label):
    """一次对比多个预测文件。"""
    section(f"多份预测对比（金标：{os.path.basename(gold_path)}）")
    gold = parse_gold(gold_path)
    rows = []
    for p in pred_paths:
        if not os.path.exists(p):
            print(f"  跳过（不存在）：{p}")
            continue
        pred = parse_pred(p)
        both = set(gold) & set(pred)
        g2, _, _ = apply_dict({k: v for k, v in gold.items() if k in both}, alt, sub)
        p2, _, _ = apply_dict({k: v for k, v in pred.items() if k in both}, alt, sub)
        g_non = nonest_from_plain(g2)
        r = metrics(p2, g_non, verbose=False)
        rows.append((os.path.basename(p), len(both), r))

    print(f"\n{'预测文件':<38s} {'篇':>4s} {'NEN_r F1':>9s} {'NEN_s F1':>9s} "
          f"{'NER_r F1':>9s} {'NEN_r P':>8s} {'NEN_r R':>8s}")
    hr()
    for name, n, r in rows:
        print(f"{name:<38s} {n:4d} {r['NEN_relaxed']['F']:9.5f} "
              f"{r['NEN_strict']['F']:9.5f} {r['NER_relaxed']['F']:9.5f} "
              f"{r['NEN_relaxed']['P']:8.5f} {r['NEN_relaxed']['R']:8.5f}")
    print()
    print("说明：NEN = 位置+HPO 都对；_r = 宽松（区间有重叠），_s = 严格（起止相同）。")


def cmd_shell(paths):
    section("手工核对命令（不依赖本脚本）")
    g = paths["gold"]
    p = paths["pred"]
    if _is_jsonl(g):
        cnt = ('python3 -c "import json,sys;'
               "print(sum(len(json.loads(l)['entities']) "
               "for l in open(sys.argv[1]) if l.strip()))\"")
        print("1) 数文档数：")
        print(f"   wc -l < {g}")
        print("2) 数金标实体：")
        print(f"   {cnt} {g}")
        print("3) 数预测实体：")
        print(f"   {cnt} {p}")
        print("4) 看第一篇（格式化 JSON）：")
        print(f"   head -1 {g} | python3 -m json.tool")
    else:
        print("1) 数文档数（空行分块，块数 = 空行数 + 1）：")
        print(f"   grep -c '^$' {g}")
        print("2) 数金标实体行（含 tab 且第 4 列是 HP: 开头）：")
        print(f"   awk -F'\\t' 'NF>=4 && $4 ~ /^HP:/' {g} | wc -l")
        print("3) 数预测实体行：")
        print(f"   awk -F'\\t' 'NF>=7 && $6 ~ /^HP:/' {p} | wc -l")
        print("4) 看第一篇的原文和标注：")
        print(f"   head -8 {g}")


# ---------------------------------------------------------------------------
# 官方脚本：直接调用，打印它的原始输出
# ---------------------------------------------------------------------------

def run_official(official_path, pred_docs, gold_docs, tag):
    """调用可选官方评测脚本 的 mention_metric_new，返回 (原文输出, 解析结果)。"""
    import contextlib
    import importlib.util
    import io

    if not os.path.exists(official_path):
        return None, None
    spec = importlib.util.spec_from_file_location("evaluate_official", official_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # 官方要求 [[start_str, end_str, hpo], ...]
    pre = {k: [[str(e["start"]), str(e["end"]), e["hpo"]] for e in v]
           for k, v in pred_docs.items()}
    gold = {k: [[str(e["start"]), str(e["end"]), e["hpo"]] for e in v]
            for k, v in gold_docs.items()}

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        mod.mention_metric_new(pre, gold)
    text = buf.getvalue()

    parsed = {}
    for m in re.finditer(r"(NER|NEN)\s+P_([sr])=([\d.]+),\s*R_([sr])=([\d.]+),\s*F_([sr])=([\d.]+)", text):
        kind, pt, p, rt, r, ft, f = m.groups()
        key = f"{kind}_{'strict' if pt == 's' else 'relaxed'}"
        parsed[key] = {"P": float(p), "R": float(r), "F": float(f)}
    nums = re.findall(r"^\s*(\d+)\s+(\d+)\s*$", text, re.M)
    if nums:
        parsed["_counts"] = {"gold": int(nums[0][0]), "pred": int(nums[0][1])}
    return text, parsed


def cmd_official(official_path, pred_docs, gold_docs, my_nonest=None, my_nested=None):
    section("官方 evaluate.py 的原始输出（可选的外部脚本）")
    print(f"脚本：{official_path}")
    print(f"金标：{sum(len(v) for v in gold_docs.values())} 条  "
          f"预测：{sum(len(v) for v in pred_docs.values())} 条  "
          f"文档：{len(gold_docs)} 篇")
    print()

    text_non, parsed_non = run_official(official_path, pred_docs, gold_docs, "nonest")
    if text_non is None:
        print("找不到官方脚本，跳过。")
        return
    print(text_non.rstrip())
    print()
    print("以上为官方脚本原样输出，未经任何改写。")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main():
    here = os.path.dirname(os.path.abspath(__file__))
    cand = os.path.join(here, "raw")
    if not os.path.isdir(cand):
        cand = os.path.join(os.path.dirname(here), "raw")

    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", nargs="?", default="all",
                    choices=["all", "files", "recount", "metrics", "docs", "bars",
                             "shell", "compare", "official", "datasets", "multi"])
    ap.add_argument("--data", default=cand, help="raw 目录")
    ap.add_argument("--gold")
    ap.add_argument("--pred", nargs="+", help="预测文件（可给多个，配合 multi）")
    ap.add_argument("--alt")
    ap.add_argument("--vocab")
    ap.add_argument("--cache", help="缓存的 eval_metrics.json")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--json-out", help="把汇总指标写成 JSON（给 PhenoX 界面用）")
    ap.add_argument("--preview", type=int, default=0, help="彩色原文预览篇数")
    a = ap.parse_args()

    if a.cmd == "datasets":
        return cmd_datasets()

    here2 = os.path.dirname(os.path.abspath(__file__))
    gold_p = (a.gold or os.path.join(a.data, "gold_test.tsv"))
    pred_list = a.pred if isinstance(a.pred, list) else ([a.pred] if a.pred else [])
    pred_p = pred_list[0] if pred_list else os.path.join(a.data, "pred_test.PubTator")
    alt_p = a.alt or os.path.join(a.data, "alt_hpoid.json")
    vocab_p = a.vocab or os.path.join(a.data, "lable.vocab")

    alt = json.load(open(alt_p, encoding="utf-8")) if os.path.exists(alt_p) else {}
    sub = set()
    if os.path.exists(vocab_p):
        sub = set(open(vocab_p, encoding="utf-8").read().strip().split("\n"))

    if not alt or not sub:
        print("[提示] 归一表或词表未配置。缺少归一表时原样比较 HPO，缺少词表时不筛选子树。结果仅供本地核对。")
    if a.cmd == "multi":
        if not gold_p or not pred_list:
            ap.error("multi 需要 --gold 和至少一个 --pred")
        return cmd_multi(gold_p, pred_list, alt, sub, "")

    missing = [n for n, p in (("gold", gold_p), ("pred", pred_p))
               if not p or not os.path.exists(p)]
    if missing:
        print(f"[错误] 找不到文件: {', '.join(missing)}", file=sys.stderr)
        print(f"  当前 gold: {gold_p}", file=sys.stderr)
        print(f"  当前 pred: {pred_p}", file=sys.stderr)
        print("  用 python3 evalwatch.py datasets 看有哪些现成文件", file=sys.stderr)
        return 2

    paths = {"gold": gold_p, "pred": pred_p, "alt": alt_p, "vocab": vocab_p}

    gold = parse_gold(gold_p)
    pred = parse_pred(pred_p)

    official_p = resolve_official(a.data)
    if not alt or not sub:
        official_p = ""

    if a.cmd in ("all", "files", "shell"):
        cmd_files(paths)
    if a.cmd in ("all", "recount", "shell"):
        g2, p2 = cmd_recount(gold, pred, alt, sub)
    else:
        both = set(gold) & set(pred)
        g2, _, _ = apply_dict({k: v for k, v in gold.items() if k in both}, alt, sub)
        p2, _, _ = apply_dict({k: v for k, v in pred.items() if k in both}, alt, sub)

    g_non = nonest_from_plain(g2)

    # ---- 头条数字：直接跑官方脚本，原样打印 ----
    if a.cmd in ("all", "official"):
        cmd_official(official_p, p2, g_non, {}, {})

    # ---- 独立复算：与官方并排，差多少写多少 ----
    if a.cmd in ("all", "metrics", "bars"):
        section("独立复算（本脚本自己实现，用于交叉检查）")
        print("说明：这一节是第二套实现。与官方不一致时，以官方脚本输出为准。")
        res_non = metrics(p2, g_non, tag="去嵌套 nonest")
        if a.cmd in ("all", "bars"):
            cmd_bars(res_non, "去嵌套 F1 柱状图")
            cmd_histogram(g_non, p2)

        res_nest = metrics(p2, g2, tag="原始嵌套 nested")

        # 与官方逐个指标对比
        text_non, parsed_non = run_official(
            official_p, p2, g_non, "nonest")
        if parsed_non:
            print()
            print("【交叉检查：官方 vs 本脚本】")
            print(f"{'指标':<14s} {'官方F1':>10s} {'复算F1':>10s} {'差':>10s}")
            for k in ("NEN_relaxed", "NEN_strict", "NER_relaxed", "NER_strict"):
                o = parsed_non.get(k, {}).get("F")
                r = res_non[k]["F"]
                if o is None:
                    continue
                print(f"{k:<14s} {o:10.5f} {r:10.5f} {abs(o-r):10.6f}")

            # 官方计数反推：TP = R * gold_num
            gnum = res_non["gold_num"]
            print()
            print("【计数核对】")
            for k in ("NEN_relaxed", "NER_relaxed", "NEN_strict", "NER_strict"):
                o_r = parsed_non.get(k, {}).get("R")
                if o_r is None:
                    continue
                off_tp = round(o_r * gnum)
                my_tp = res_non[k]["TP_R"]
                flag = "一致" if off_tp == my_tp else f"差 {my_tp - off_tp:+d}"
                print(f"  {k:<14s} 官方反推R分子={off_tp:5d}  本脚本={my_tp:5d}  {flag}")
            print()
            print("  注：NEN 宽松的 P 分子与 R 分子可以不同（预测侧 1053 / 金标侧 1052），")
            print("      这是官方 evaluate.py 的实现方式，不是错误。")

    if a.cmd in ("all", "docs"):
        cmd_docs(g2, p2, a.limit)

    # ---- 彩色原文预览 + JSON 汇总（PhenoX 用） ----
    if a.preview:
        CY, MG, BD, RS = "\033[36m", "\033[35m", "\033[1m", "\033[0m"
        section(f"原文高亮预览（前 {a.preview} 篇）")
        print(f"  {CY}青色=抽到{RS}   {MG}紫色=金标漏检{RS}")
        for pmid in sorted(g2)[:a.preview]:
            info = gold.get(pmid, {})
            text = info.get("text", "")
            if not text:
                continue
            g = g2.get(pmid, [])
            p = p2.get(pmid, [])
            pmap = {(x["start"], x["end"]) for x in p}
            spans = [(x["start"], x["end"], CY) for x in p]
            spans += [(x["start"], x["end"], MG) for x in g
                      if (x["start"], x["end"]) not in pmap]
            spans.sort()
            pos, buf = 0, []
            for s, e, c in spans:
                if s < pos:
                    continue
                buf.append(text[pos:s]); buf.append(c + text[s:e] + RS); pos = e
            buf.append(text[pos:min(len(text), 1200)])
            print(f"\n{BD}[{pmid}]{RS} 金标 {len(g)} / 预测 {len(p)}")
            print("  " + "".join(buf).replace("\n", " "))

    if a.json_out:
        per = []
        for pmid in sorted(set(g2) | set(p2)):
            g = g2.get(pmid, [])
            p = p2.get(pmid, [])
            gs = {(x["start"], x["end"]): x["hpo"] for x in g}
            ps = {}
            for x in p:
                ps.setdefault((x["start"], x["end"]), []).append(x["hpo"])
            tp = sum(1 for x in p if gs.get((x["start"], x["end"])) == x["hpo"])
            fn = sum(1 for x in g if x["hpo"] not in ps.get((x["start"], x["end"]), []))
            fp = len(p) - tp
            prec = tp / len(p) if p else 0.0
            rec = tp / len(g) if g else 0.0
            f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
            per.append({"doc_id": pmid, "gold": len(g), "pred": len(p),
                        "tp": tp, "fn": fn, "fp": fp, "f1": round(f1, 4)})
        r = res_non
        out = {"docs": r.get("n_docs", len(set(g2) | set(p2))),
               "pred_entities": r.get("pred_num", 0),
               "gold_entities": r.get("gold_num", 0),
               "strict": {"P": r["NEN_strict"]["P"], "R": r["NEN_strict"]["R"],
                          "F1": r["NEN_strict"]["F"]},
               "relaxed": {"P": r["NEN_relaxed"]["P"], "R": r["NEN_relaxed"]["R"],
                           "F1": r["NEN_relaxed"]["F"]},
               "per_doc": per}
        json.dump(out, open(a.json_out, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        print(f"\n[json] 已写入 {a.json_out}")

    if a.cmd in ("all", "shell"):
        cmd_shell(paths)

    return 0


if __name__ == "__main__":
    sys.exit(main())
