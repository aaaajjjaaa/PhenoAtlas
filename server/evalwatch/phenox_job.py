#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PhenoX 远端任务：对一批文本做表型抽取，有金标则算指标。

输入目录结构（由客户端通过 SSH 上传）：
  jobdir/texts.jsonl   {"doc_id": "...", "text": "..."}
  jobdir/gold.jsonl    {"doc_id": "...", "entities": [{"start","end","text","hpo"}]}  ← 可选

输出：
  jobdir/pred.jsonl    预测
  jobdir/result.json   汇总指标
  最后一行 stdout：PHENOX_RESULT <json 单行>
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

API = os.environ.get("PHENO_API", "http://127.0.0.1:18000")
endpoint = Path.cwd() / "pheno_api.txt"
if endpoint.is_file() and not os.environ.get("PHENO_API"):
    API = endpoint.read_text("utf-8-sig").strip().rstrip("/")
CHUNK = 9000


def extract(text, threshold, timeout=600):
    body = json.dumps({"text": text, "model_type": "bioformer",
                       "only_longest": True, "abbr_recog": True,
                       "threshold": threshold}).encode()
    req = urllib.request.Request(API + "/extract", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read().decode())
    if not d.get("success"):
        raise RuntimeError(d.get("message", "extract failed"))
    return [{"start": int(e["start"]), "end": int(e["end"]),
             "text": e.get("text", ""), "hpo": str(e.get("hpo_id") or "")}
            for e in d.get("entities", []) if str(e.get("hpo_id", "")).startswith("HP:")]


def extract_long(text, threshold):
    if len(text) <= CHUNK:
        return extract(text, threshold)
    out, seen = [], set()
    for off in range(0, len(text), CHUNK):
        for e in extract(text[off:off + CHUNK], threshold):
            key = (e["start"] + off, e["end"] + off, e["hpo"])
            if key in seen:
                continue
            seen.add(key)
            out.append({"start": e["start"] + off, "end": e["end"] + off,
                        "text": e["text"], "hpo": e["hpo"]})
    return out


# ---------------------------------------------------------------------------
# 可选：用本地大模型直接做表型抽取（实验性）
# ---------------------------------------------------------------------------

LLM_PROMPT = """Extract all phenotype mentions from the article below.
Return ONLY a JSON array of exact substrings copied from the text, e.g. ["seizures","hypotonia"].
Do not explain. If none, return [].

Article:
{text}
"""


def llm_extract_all(texts, model_path, max_new_tokens=256, gpu="0"):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    print(f"[llm] 加载模型 {model_path}", flush=True)
    tok = AutoTokenizer.from_pretrained(model_path, use_fast=False, local_files_only=True)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    model = AutoModelForCausalLM.from_pretrained(
        model_path, torch_dtype=torch.bfloat16, device_map=f"cuda:{gpu}",
        local_files_only=True).eval()
    print("[llm] 模型就绪", flush=True)

    out = []
    for i, (did, text) in enumerate(texts, 1):
        # 控制长度，避免超上下文
        prompt = LLM_PROMPT.format(text=text[:6000])
        ids = tok.apply_chat_template([{"role": "user", "content": prompt}],
                                      tokenize=False, add_generation_prompt=True)
        inp = tok(ids, return_tensors="pt").to(f"cuda:{gpu}")
        with torch.no_grad():
            gen = model.generate(**inp, max_new_tokens=max_new_tokens, do_sample=False,
                                 pad_token_id=tok.eos_token_id)
        raw = tok.decode(gen[0][inp["input_ids"].shape[1]:], skip_special_tokens=True)
        m = re.search(r"\[.*\]", raw, re.S)
        names = []
        if m:
            try:
                names = json.loads(m.group(0))
            except Exception:
                names = []
        ents, seen = [], set()
        for n in names if isinstance(names, list) else []:
            if not isinstance(n, str) or not n.strip():
                continue
            k = n.strip().lower()
            idx = text.lower().find(k)
            while idx != -1:
                key = (idx, idx + len(k))
                if key not in seen:
                    seen.add(key)
                    ents.append({"start": idx, "end": idx + len(k),
                                 "text": text[idx:idx + len(k)], "hpo": ""})
                idx = text.lower().find(k, idx + 1)
        out.append({"doc_id": did, "entities": ents})
        if i % 5 == 0 or i == len(texts):
            print(f"  [llm] {i}/{len(texts)}", flush=True)
    return out


def prf(tp_p, tp_r, n_pred, n_gold):
    """官方口径：P 用预测侧命中，R 用金标侧命中。"""
    if not n_pred or not n_gold:
        return {"P": 0.0, "R": 0.0, "F1": 0.0}
    P = tp_p / n_pred
    R = tp_r / n_gold
    F = 2 * P * R / (P + R) if (P + R) else 0.0
    return {"P": P, "R": R, "F1": F}


# --------------------------- 终端报表（彩色） ---------------------------
CY, MG, YL, GR, BD, RS = "\033[36m", "\033[35m", "\033[33m", "\033[32m", "\033[1m", "\033[0m"


def _hl(text, gold, pred, limit=900):
    """青=抽到，紫=金标漏检。"""
    spans = []
    pmap = {(p["start"], p["end"]) for p in pred}
    for p in pred:
        spans.append((p["start"], p["end"], CY))
    for g in gold:
        if (g["start"], g["end"]) not in pmap:
            spans.append((g["start"], g["end"], MG))
    spans.sort()
    pos, out = 0, []
    for s, e, c in spans:
        if s < pos or s >= limit:
            continue
        out.append(text[pos:s])
        out.append(c + text[s:min(e, limit)] + RS)
        pos = min(e, limit)
    out.append(text[pos:limit])
    s = "".join(out).replace("\n", " ")
    return s + (" …" if len(text) > limit else "")


def report(out, results, gold):
    n_pred = out["pred_entities"]
    print()
    print(f"{BD}{'=' * 68}{RS}")
    print(f"{BD} PhenoX 检测报告{RS}")
    print(f"{'=' * 68}")
    print(f"  文档 {out['docs']} 篇   预测实体 {n_pred} 条   "
          f"耗时 {out['seconds']}s   模型 {out.get('model', 'phenotagger')}")
    if out.get("has_gold"):
        print(f"  金标实体 {out['gold_entities']} 条")
        print(f"  宽松  P={out['relaxed']['P']:.4f}  R={out['relaxed']['R']:.4f}  "
              f"{BD}F1={out['relaxed']['F1']:.4f}{RS}")
        print(f"  严格  P={out['strict']['P']:.4f}  R={out['strict']['R']:.4f}  "
              f"F1={out['strict']['F1']:.4f}")
    print(f"{'-' * 68}")
    print(f"  {'文档':<14}{'字符':>7}{'金标':>6}{'预测':>6}{'TP':>5}{'FN':>5}{'FP':>5}{'F1':>8}")
    print(f"{'-' * 68}")
    for d in out.get("per_doc", []):
        print(f"  {d['doc_id']:<14}{d.get('chars', 0):>7}{d.get('gold', 0):>6}"
              f"{d.get('pred', 0):>6}{d.get('tp', 0):>5}{d.get('fn', 0):>5}"
              f"{d.get('fp', 0):>5}{d.get('f1', 0):>8.4f}")
    print(f"{'-' * 68}")

    for did, text, ents in results[:5]:
        g = gold.get(did, [])
        print(f"\n{BD}[{did}]{RS}  {len(text)} 字符，预测 {len(ents)} 条")
        if ents:
            shown = "; ".join(f"{e['text']}{'' if not e.get('hpo') else ' [' + e['hpo'] + ']'}"
                              for e in ents[:12])
            print(f"  抽到: {shown}" + (" …" if len(ents) > 12 else ""))
        print(f"  原文: {_hl(text, g, ents)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobdir", required=True)
    ap.add_argument("--threshold", type=float, default=0.95)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--llm", default="", help="用本地大模型抽取时的模型路径")
    ap.add_argument("--predict-only", action="store_true", help="只做抽取，写出 pred.jsonl")
    a = ap.parse_args()

    jd = os.path.expanduser(a.jobdir)
    texts = [json.loads(l) for l in open(os.path.join(jd, "texts.jsonl"), encoding="utf-8") if l.strip()]
    gold_path = os.path.join(jd, "gold.jsonl")
    gold = {}
    if os.path.exists(gold_path):
        for l in open(gold_path, encoding="utf-8"):
            if l.strip():
                d = json.loads(l)
                gold[d["doc_id"]] = d.get("entities", [])

    print(f"[1/4] 载入 {len(texts)} 篇文本" + (f"，其中 {len(gold)} 篇带金标" if gold else "（无金标）"), flush=True)

    results, pred_rows = [], []
    t0 = time.time()
    ok = 0
    if a.llm:
        print(f"[2/4] 使用本地模型抽取：{a.llm}", flush=True)
        pairs = [(d["doc_id"], d.get("text", "")) for d in texts]
        try:
            pred_rows = llm_extract_all(pairs, a.llm)
        except Exception as e:  # noqa: BLE001
            print(f"  [失败] LLM 抽取异常：{e}", flush=True)
            return 1
        results = [(r["doc_id"], dict(pairs).get(r["doc_id"], ""), r["entities"])
                   for r in pred_rows]
        ok = len(results)
    else:
        for i, d in enumerate(texts, 1):
            did, text = d["doc_id"], d.get("text", "")
            try:
                ents = extract_long(text, a.threshold)
                ok += 1
            except Exception as e:  # noqa: BLE001
                print(f"  [失败] {did}: {e}", flush=True)
                ents = []
            pred_rows.append({"doc_id": did, "entities": ents})
            results.append((did, text, ents))
            if i % 10 == 0 or i == len(texts):
                print(f"  [2/4] 抽取 {i}/{len(texts)}，累计 {sum(len(r[2]) for r in results)} 实体", flush=True)

    with open(os.path.join(jd, "pred.jsonl"), "w", encoding="utf-8") as f:
        for r in pred_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    n_pred = sum(len(r["entities"]) for r in pred_rows)
    elapsed = time.time() - t0
    if ok != len(texts):
        print("[失败] 部分文档未完成，停止评测。", flush=True)
        return 1
    if a.predict_only:
        print(f"[done] {len(pred_rows)} 篇 / {n_pred} 实体 / {elapsed:.1f}s -> pred.jsonl", flush=True)
        return 0
    print(f"[3/4] 抽取完成：{ok}/{len(texts)} 篇成功，{n_pred} 个实体，{elapsed:.1f}s", flush=True)

    out = {"docs": len(texts), "ok": ok, "pred_entities": n_pred,
           "seconds": round(elapsed, 2), "has_gold": bool(gold),
           "per_doc": [{"doc_id": did, "chars": len(t),
                        "pred": len(ents)} for did, t, ents in results]}

    if gold and not a.llm:
        tp_ps = tp_pr = tp_rs = tp_rr = 0
        n_gold = 0
        per = []
        for did, text, ents in results:
            g = gold.get(did)
            if g is None:
                per.append({"doc_id": did, "chars": len(text), "pred": len(ents),
                            "gold": 0, "tp": 0, "fn": 0, "fp": len(ents), "f1": 0.0})
                continue
            n_gold += len(g)
            gmap = {(e["start"], e["end"]): e["hpo"] for e in g}
            span_pre = {}
            for p in ents:
                span_pre.setdefault((p["start"], p["end"]), []).append(p["hpo"])
            d_tp = d_fn = 0
            for p in ents:
                k = (p["start"], p["end"])
                if k in gmap:
                    tp_ps += 1
                    if p["hpo"] == gmap[k]:
                        tp_pr += 1
                        d_tp += 1
            for e in g:
                k = (e["start"], e["end"])
                if k in span_pre:
                    tp_rs += 1
                    if e["hpo"] in span_pre[k]:
                        tp_rr += 1
                else:
                    d_fn += 1
            d_fp = len(ents) - d_tp
            prec = d_tp / len(ents) if ents else 0.0
            rec = d_tp / len(g) if g else 0.0
            f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
            per.append({"doc_id": did, "chars": len(text), "pred": len(ents),
                        "gold": len(g), "tp": d_tp, "fn": d_fn, "fp": d_fp,
                        "f1": round(f1, 4)})
        out["per_doc"] = per
        out["gold_entities"] = n_gold
        out["strict"] = prf(tp_ps, tp_rs, n_pred, n_gold)
        out["relaxed"] = prf(tp_pr, tp_rr, n_pred, n_gold)
        out["tp"] = {"strict_p": tp_ps, "strict_r": tp_rs,
                     "relax_p": tp_pr, "relax_r": tp_rr}
    else:
        print("[4/4] 无金标，跳过评测", flush=True)

    out["model"] = "llm" if a.llm else "phenotagger"
    with open(os.path.join(jd, "result.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    try:
        report(out, results, gold)
    except Exception as e:  # noqa: BLE001
        print(f"[报表渲染失败] {e}", flush=True)
    print("\n结果已写入 result.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
