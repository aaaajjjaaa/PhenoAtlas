# -*- coding: utf-8 -*-
"""
竞赛模式：面向中文电子病历的医学实体及关系抽取（阿里天池赛制）

- 子任务1：全实体类型概念识别（8 类：Symptom / Exam / Lab / Imaging / Drug / Operation / Anatomy / Disease）
- 子任务2：特定患者类型概念识别（患者-实体关联，relation_type 形如 patient_symptom）

支持 JSONL 输入解析 → 批量抽取 → 提交格式 JSONL 导出 → 按官方公式评测。
"""
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed




from extractor import extract

# =====================================================================
# 规范定义
# =====================================================================
ENTITY_TYPES = ["Symptom", "Exam", "Lab", "Imaging", "Drug", "Operation", "Anatomy", "Disease"]
TYPE_CN = {"Symptom": "症状", "Exam": "检查", "Lab": "化验", "Imaging": "影像",
           "Drug": "药物", "Operation": "手术", "Anatomy": "解剖部位", "Disease": "疾病"}
TYPE_COLOR = {"Symptom": "#d9534f", "Exam": "#4a7ebb", "Lab": "#2e9e6b", "Imaging": "#8e6bb5",
              "Drug": "#d98a1f", "Operation": "#3f8f9e", "Anatomy": "#7a8b99", "Disease": "#b5423a"}
RELATION_TYPES = [f"patient_{t.lower()}" for t in ENTITY_TYPES]

# 中英文别名 → 规范类型（提升大模型输出不规范时的鲁棒性）
TYPE_ALIAS = {
    "symptom": "Symptom", "sign": "Symptom", "症状": "Symptom", "体征": "Symptom", "临床表现": "Symptom",
    "phenotype": "Symptom", "表型": "Symptom",
    "exam": "Exam", "examination": "Exam", "检查": "Exam", "体格检查": "Exam", "test": "Exam",
    "lab": "Lab", "laboratory": "Lab", "化验": "Lab", "检验": "Lab", "实验室检查": "Lab", "指标": "Lab",
    "imaging": "Imaging", "影像": "Imaging", "影像学": "Imaging", "radio": "Imaging",
    "drug": "Drug", "medication": "Drug", "药物": "Drug", "用药": "Drug", "药品": "Drug",
    "operation": "Operation", "surgery": "Operation", "手术": "Operation", "手术操作": "Operation",
    "anatomy": "Anatomy", "部位": "Anatomy", "解剖": "Anatomy", "解剖部位": "Anatomy", "body": "Anatomy",
    "disease": "Disease", "疾病": "Disease", "诊断": "Disease",
}
# 关系类型别名 → 规范关系
RELATION_ALIAS = {
    "patient_symptom": "patient_symptom", "患者-症状": "patient_symptom", "suffer": "patient_symptom",
    "patient_disease": "patient_disease", "患者-疾病": "patient_disease",
    "patient_lab": "patient_lab", "患者-化验": "patient_lab",
    "patient_exam": "patient_exam", "患者-检查": "patient_exam",
    "patient_imaging": "patient_imaging", "患者-影像": "patient_imaging",
    "patient_drug": "patient_drug", "患者-药物": "patient_drug",
    "patient_operation": "patient_operation", "患者-手术": "patient_operation",
    "patient_anatomy": "patient_anatomy", "患者-解剖部位": "patient_anatomy",
}

COMP_PROMPT = """你是中文电子病历医学实体与关系抽取专家。
请从下面文本中抽取所有医学实体，以及每个实体与患者之间的关系。

实体类型只能从下列 8 类中选择，必须使用英文原名：
Symptom（症状，如发热、乏力、咳嗽）
Exam（检查，如体格检查、心电图、腹部触诊）
Lab（化验，如血常规、ALT、白细胞计数）
Imaging（影像，如胸部CT、腹部超声、X线）
Drug（药物，如胰岛素、阿司匹林）
Operation（手术，如胆囊切除术、气管插管）
Anatomy（解剖部位，如左肺下叶、胰腺体尾部）
Disease（疾病，如肺炎、2型糖尿病）

要求：
1. 尽可能抽全，包含嵌套实体：例如"左肺下叶肺炎"中，Anatomy="左肺下叶"、Disease="肺炎" 都要输出。
2. 实体 text 必须与原文完全一致，不要改写、不要翻译、不要补充。
3. 关系类型只能取：{relation_types}。
4. 只输出纯净的 JSON，不要用 ```json 包裹，不要任何解释。
5. 输出格式：
{{
  "entities": [{{"text": "发热", "type": "Symptom"}}],
  "relations": [{{"patient": "患者", "entity": "发热", "type": "patient_symptom"}}]
}}

文本：
{text}
""".replace("{relation_types}", " / ".join(RELATION_TYPES)).replace("{{","{").replace("}}","}")


# =====================================================================
# 数据读写
# =====================================================================
def normalize_type(raw_type):
    """把任意写法的实体类型收敛到规范 8 类；无法识别返回 None"""
    if not raw_type:
        return None
    t = str(raw_type).strip()
    if t in ENTITY_TYPES:
        return t
    return TYPE_ALIAS.get(t.lower()) or TYPE_ALIAS.get(t)


def normalize_relation(raw_type):
    if not raw_type:
        return None
    t = str(raw_type).strip()
    if t in RELATION_TYPES:
        return t
    return RELATION_ALIAS.get(t.lower()) or RELATION_ALIAS.get(t)


def _iter_full_text(full_text):
    """full_text 可能是 str / dict / list，统一取出文本片段"""
    if not full_text:
        return []
    if isinstance(full_text, str):
        return [full_text]
    if isinstance(full_text, dict):
        return [str(full_text.get("text") or full_text.get("content") or "")]
    if isinstance(full_text, list):
        out = []
        for seg in full_text:
            if isinstance(seg, str):
                out.append(seg)
            elif isinstance(seg, dict):
                out.append(str(seg.get("text") or seg.get("content") or ""))
        return out
    return []


def build_doc_text(raw):
    """把一条数据拼成用于抽取的整篇文本（title + abstract + full_text）"""
    parts = []
    title = str(raw.get("title") or "").strip()
    abstract = str(raw.get("abstract") or "").strip()
    if title:
        parts.append(title)
    if abstract:
        parts.append(abstract)
    parts.extend(p for p in (s.strip() for s in _iter_full_text(raw.get("full_text"))) if p)
    if not parts:
        # 兜底：有些数据可能把正文放在 text / content 字段
        parts = [str(raw.get("text") or raw.get("content") or "").strip()]
    return "\n".join(p for p in parts if p)


def normalize_doc(raw, index=0):
    """把一条原始 JSON 统一成内部结构"""
    if not isinstance(raw, dict):
        return None
    text = build_doc_text(raw)
    patient_id = str(raw.get("patient_id") or raw.get("patient") or f"P{index + 1}")
    gold_entities = []
    for e in raw.get("entities") or []:
        if not isinstance(e, dict):
            continue
        t = str(e.get("text") or "").strip()
        ty = normalize_type(e.get("type"))
        if not t or not ty:
            continue
        gold_entities.append({
            "id": str(e.get("id") or f"T{len(gold_entities) + 1}"),
            "type": ty, "text": t,
            "offset": int(e.get("offset", -1)), "length": int(e.get("length", len(t))),
        })
    gold_assoc = []
    for a in raw.get("associations") or []:
        if not isinstance(a, dict):
            continue
        gold_assoc.append({
            "id": str(a.get("id") or f"A{len(gold_assoc) + 1}"),
            "patient_id": str(a.get("patient_id") or patient_id),
            "entity_id": str(a.get("entity_id") or ""),
            "relation_type": normalize_relation(a.get("relation_type")) or str(a.get("relation_type") or ""),
        })
    return {
        "pmcid": str(raw.get("pmcid") or raw.get("pmc_id") or raw.get("id") or f"DOC{index + 1}"),
        "pmid": str(raw.get("pmid") or ""),
        "patient_id": patient_id,
        "title": str(raw.get("title") or "")[:120],
        "text": text,
        "gold_entities": gold_entities,
        "gold_associations": gold_assoc,
        "raw": raw,
    }


def parse_jsonl(content):
    """解析 JSONL：每行一个 JSON；也容忍整体是一个 JSON 数组"""
    if isinstance(content, bytes):
        content = content.decode("utf-8", errors="ignore")
    content = (content or "").strip()
    docs, errors = [], []
    if not content:
        return docs, ["文件为空"]

    stripped = content.lstrip()
    if stripped.startswith("["):
        try:
            arr = json.loads(stripped)
            for i, item in enumerate(arr):
                d = normalize_doc(item, i)
                if d:
                    docs.append(d)
                else:
                    errors.append(f"第 {i + 1} 条不是合法的 JSON 对象")
            return docs, errors
        except json.JSONDecodeError as e:
            errors.append(f"整体解析为数组失败：{e}")

    for i, line in enumerate(content.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            d = normalize_doc(json.loads(line), len(docs))
            if d:
                docs.append(d)
            else:
                errors.append(f"第 {i + 1} 行不是合法的 JSON 对象")
        except json.JSONDecodeError as e:
            errors.append(f"第 {i + 1} 行 JSON 解析失败：{e.msg}")
    return docs, errors


def to_jsonl(records):
    return "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n"


# =====================================================================
# 抽取 → 提交格式
# =====================================================================
def chunk_by_chars(text, size=2500, overlap=200):
    if len(text) <= size:
        return [text]
    chunks, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        chunks.append(text[start:end])
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return chunks


def _merge_raw(raw_list):
    ents, rels, seen_e, seen_r = [], [], set(), set()
    for r in raw_list:
        for e in r.get("entities", []) or []:
            t = str(e.get("text") or "").strip()
            ty = normalize_type(e.get("type"))
            if not t or not ty:
                continue
            key = (t.lower(), ty)
            if key in seen_e:
                continue
            seen_e.add(key)
            ents.append({"text": t, "type": ty})
        for rel in r.get("relations", []) or []:
            pt = str(rel.get("patient") or rel.get("head") or "").strip()
            et = str(rel.get("entity") or rel.get("tail") or "").strip()
            rt = normalize_relation(rel.get("type"))
            if not et or not rt:
                continue
            key = (pt.lower(), et.lower(), rt)
            if key in seen_r:
                continue
            seen_r.add(key)
            rels.append({"patient": pt, "entity": et, "type": rt})
    return {"entities": ents, "relations": rels}


def extract_doc_raw(doc, provider, threads):
    """对单篇文档做抽取（长文按字符切块并合并）"""
    text = doc["text"]
    chunks = chunk_by_chars(text)
    if len(chunks) == 1:
        return extract(text, provider, 1, "zh", prompt_template=COMP_PROMPT)
    results = []
    with ThreadPoolExecutor(max_workers=max(1, min(threads, len(chunks)))) as ex:
        futs = [ex.submit(extract, c, provider, 1, "zh", COMP_PROMPT) for c in chunks]
        for f in as_completed(futs):
            results.append(f.result())
    return _merge_raw(results)


def build_predictions(doc, raw):
    """把大模型输出转成竞赛提交格式（含 offset/length 与 associations）"""
    text = doc["text"]
    entities, used = [], set()
    cursor = {}
    dropped = 0

    for e in raw.get("entities", []):
        t = str(e.get("text") or "").strip()
        ty = normalize_type(e.get("type"))
        if not t or not ty:
            continue
        key = (t.lower(), ty)
        if key in used:
            continue
        used.add(key)
        positions = [m.start() for m in re.finditer(re.escape(t), text)]
        idx = cursor.get(key, 0)
        if idx < len(positions):
            offset = positions[idx]
        elif positions:
            offset = positions[0]
        else:
            dropped += 1
            continue
        cursor[key] = idx + 1
        entities.append({"type": ty, "text": t, "offset": offset, "length": len(t)})

    # 同一位置重复的只保留一个，并按偏移排序后编号
    entities.sort(key=lambda x: (x["offset"], -x["length"]))
    final, seen_pos = [], set()
    for e in entities:
        poskey = (e["offset"], e["length"], e["type"])
        if poskey in seen_pos:
            continue
        seen_pos.add(poskey)
        final.append(e)
    entities = [{"id": f"T{i + 1}", **e} for i, e in enumerate(final)]

    text2id = {e["text"].lower(): e["id"] for e in entities}
    id2text = {e["id"]: e["text"] for e in entities}

    associations, seen_a = [], set()
    for r in raw.get("relations", []):
        et = str(r.get("entity") or r.get("tail") or "").strip().lower()
        rt = normalize_relation(r.get("type"))
        if not et or not rt:
            continue
        eid = text2id.get(et)
        if not eid:
            continue
        # 若大模型给了具体患者名，保留；否则用文档的 patient_id
        pid = doc["patient_id"]
        key = (pid, eid, rt)
        if key in seen_a:
            continue
        seen_a.add(key)
        associations.append({"id": f"A{len(associations) + 1}", "patient_id": pid,
                             "entity_id": eid, "entity_text": id2text[eid],
                             "relation_type": rt})

    return {"entities": entities, "associations": associations, "dropped": dropped}


def to_submission_record(doc, pred):
    """官方提交格式：pmcid / patient_id / entities / associations
    （注意：内部用于评测匹配的 entity_text 不写进提交文件）"""
    return {
        "pmcid": doc["pmcid"],
        "patient_id": doc["patient_id"],
        "entities": [{"id": e["id"], "type": e["type"], "text": e["text"],
                      "offset": e["offset"], "length": e["length"]} for e in pred["entities"]],
        "associations": [{"id": a["id"], "patient_id": a.get("patient_id") or doc["patient_id"],
                          "entity_id": a["entity_id"], "relation_type": a["relation_type"]}
                         for a in pred["associations"]],
    }


# =====================================================================
# 评测
# =====================================================================
def _prf(tp, fp, fn):
    p = tp / (tp + fp) if (tp + fp) else 0.0
    r = tp / (tp + fn) if (tp + fn) else 0.0
    f = 2 * p * r / (p + r) if (p + r) else 0.0
    return round(p, 4), round(r, 4), round(f, 4)


def eval_mention_level(pred_docs, gold_docs, strict=True):
    """实体级：strict=True 用 (type, offset, length) 严格匹配；False 用 (type, text) 宽松匹配"""
    tp = fp = fn = 0
    for pred, gold in zip(pred_docs, gold_docs):
        def key(e):
            return (e["type"], e["offset"], e["length"]) if strict else (e["type"], e["text"].lower())
        pset = {key(e) for e in pred["entities"]}
        gset = {key(e) for e in gold["gold_entities"]}
        tp += len(pset & gset)
        fp += len(pset - gset)
        fn += len(gset - pset)
    p, r, f = _prf(tp, fp, fn)
    return {"precision": p, "recall": r, "f1": f, "tp": tp, "fp": fp, "fn": fn}


def eval_document_level(pred_docs, gold_docs, strict=True):
    """文档级：一篇文档内所有实体完全正确才算该文档正确"""
    correct = 0
    for pred, gold in zip(pred_docs, gold_docs):
        def key(e):
            return (e["type"], e["offset"], e["length"]) if strict else (e["type"], e["text"].lower())
        pset = {key(e) for e in pred["entities"]}
        gset = {key(e) for e in gold["gold_entities"]}
        if pset == gset:
            correct += 1
    n_pred, n_gold = len(pred_docs), len(gold_docs)
    p = correct / n_pred if n_pred else 0.0
    r = correct / n_gold if n_gold else 0.0
    f = 2 * p * r / (p + r) if (p + r) else 0.0
    return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f, 4), "correct_docs": correct}


def eval_associations(pred_docs, gold_docs):
    """患者-实体关联：micro-F1 与 macro-F1（按 relation_type）
    关联用 (patient_id, 实体文本, 关系类型) 匹配，避免实体编号不同导致的假错误。"""
    def key(a, doc):
        return (str(a.get("patient_id") or doc.get("patient_id") or ""),
                str(a.get("entity_text") or "").lower(),
                str(a.get("relation_type") or ""))

    micro_tp = micro_fp = micro_fn = 0
    per_type = {}
    for pred, gold in zip(pred_docs, gold_docs):
        pset = {key(a, gold) for a in pred.get("associations", [])}
        gset = {key(a, gold) for a in gold.get("gold_associations_resolved", [])}
        micro_tp += len(pset & gset)
        micro_fp += len(pset - gset)
        micro_fn += len(gset - pset)
        for rt in RELATION_TYPES:
            ps = {k for k in pset if k[2] == rt}
            gs = {k for k in gset if k[2] == rt}
            d = per_type.setdefault(rt, {"tp": 0, "fp": 0, "fn": 0})
            d["tp"] += len(ps & gs)
            d["fp"] += len(ps - gs)
            d["fn"] += len(gs - ps)

    micro = _prf(micro_tp, micro_fp, micro_fn)
    # 宏平均只统计"金标或预测中实际出现过"的关系类型：
    # 若把 8 类里从未出现的类型也计入 0 分，会系统性压低分数，不符合常规 macro-F1 口径。
    active = [v for v in per_type.values() if (v["tp"] + v["fp"] + v["fn"]) > 0]
    f1s = [_prf(d["tp"], d["fp"], d["fn"])[2] for d in active]
    macro_f1 = round(sum(f1s) / len(f1s), 4) if f1s else 0.0
    return {"micro": {"precision": micro[0], "recall": micro[1], "f1": micro[2],
                      "tp": micro_tp, "fp": micro_fp, "fn": micro_fn},
            "macro_f1": macro_f1,
            "macro_active_types": len(active),
            "per_type": {k: {"precision": _prf(v["tp"], v["fp"], v["fn"])[0],
                             "recall": _prf(v["tp"], v["fp"], v["fn"])[1],
                             "f1": _prf(v["tp"], v["fp"], v["fn"])[2], **v}
                         for k, v in per_type.items()}}


def contest_score(f1_mention, f1_doc, f1_micro, f1_macro):
    """官方公式：Score = 0.5*(0.25*F1_mention + 0.75*F1_document) + 0.5*(0.25*F1_micro + 0.75*F1_macro)"""
    return round(0.5 * (0.25 * f1_mention + 0.75 * f1_doc)
                 + 0.5 * (0.25 * f1_micro + 0.75 * f1_macro), 4)


def resolve_gold_associations(doc):
    """金标 associations 只给了 entity_id，这里补出实体文本，便于与预测做匹配"""
    id2text = {e["id"]: e["text"] for e in doc["gold_entities"]}
    out = []
    for a in doc["gold_associations"]:
        out.append({**a, "entity_text": id2text.get(a["entity_id"], "")})
    return out


def evaluate_all(pred_docs, gold_docs, strict=True):
    for g in gold_docs:
        g["gold_associations_resolved"] = resolve_gold_associations(g)
    mention = eval_mention_level(pred_docs, gold_docs, strict)
    mention_loose = eval_mention_level(pred_docs, gold_docs, False)
    document = eval_document_level(pred_docs, gold_docs, strict)
    document_loose = eval_document_level(pred_docs, gold_docs, False)
    assoc = eval_associations(pred_docs, gold_docs)
    score = contest_score(mention["f1"], document["f1"], assoc["micro"]["f1"], assoc["macro_f1"])
    score_loose = contest_score(mention_loose["f1"], document_loose["f1"],
                                assoc["micro"]["f1"], assoc["macro_f1"])
    return {"mention": mention, "mention_loose": mention_loose,
            "document": document, "document_loose": document_loose,
            "assoc": assoc, "score": score, "score_loose": score_loose}


# =====================================================================
# 示例数据 & 离线演示
# =====================================================================
def attach_offsets(text, entities):
    """给只有 text/type 的实体补上 offset/length（同名多次出现按顺序分配）"""
    cursor, out = {}, []
    for e in entities:
        t = str(e["text"]).strip()
        positions = [m.start() for m in re.finditer(re.escape(t), text)]
        idx = cursor.get(t.lower(), 0)
        if not positions:
            continue
        offset = positions[idx] if idx < len(positions) else positions[0]
        cursor[t.lower()] = idx + 1
        out.append({"id": f"T{len(out) + 1}", "type": e["type"], "text": t,
                    "offset": offset, "length": len(t)})
    return out


_DEMO_RAW = [
    {
        "pmcid": "DEMO-1",
        "pmid": "",
        "patient_id": "DEMO-P1",
        "title": "合成示例",
        "abstract": "",
        "full_text": [
            {
                "text": "模拟患者出现发热和咳嗽，完成胸部CT检查。"
            }
        ],
        "entity_list": [
            {
                "text": "发热",
                "type": "Symptom"
            },
            {
                "text": "咳嗽",
                "type": "Symptom"
            },
            {
                "text": "胸部CT",
                "type": "Imaging"
            }
        ],
        "assoc_pairs": [
            [
                "发热",
                "patient_symptom"
            ],
            [
                "咳嗽",
                "patient_symptom"
            ],
            [
                "胸部CT",
                "patient_imaging"
            ]
        ]
    },
    {
        "pmcid": "DEMO-2",
        "pmid": "",
        "patient_id": "DEMO-P2",
        "title": "合成示例",
        "abstract": "",
        "full_text": [
            {
                "text": "模拟患者因肺炎接受检查，记录了体温和白细胞计数。"
            }
        ],
        "entity_list": [
            {
                "text": "肺炎",
                "type": "Disease"
            },
            {
                "text": "体温",
                "type": "Exam"
            },
            {
                "text": "白细胞计数",
                "type": "Lab"
            }
        ],
        "assoc_pairs": [
            [
                "肺炎",
                "patient_disease"
            ],
            [
                "体温",
                "patient_exam"
            ],
            [
                "白细胞计数",
                "patient_lab"
            ]
        ]
    }
]


def _build_demo_jsonl():
    out = []
    for raw in _DEMO_RAW:
        text = build_doc_text(raw)
        ents = attach_offsets(text, raw["entity_list"])
        text2id = {e["text"].lower(): e["id"] for e in ents}
        assoc = []
        for t, rt in raw["assoc_pairs"]:
            eid = text2id.get(t.lower())
            if eid:
                assoc.append({"id": f"A{len(assoc) + 1}", "patient_id": raw["patient_id"],
                              "entity_id": eid, "relation_type": rt})
        out.append({"pmcid": raw["pmcid"], "pmid": raw["pmid"], "patient_id": raw["patient_id"],
                    "title": raw["title"], "abstract": raw["abstract"],
                    "full_text": raw["full_text"], "entities": ents, "associations": assoc})
    return "\n".join(json.dumps(d, ensure_ascii=False) for d in out)


DEMO_JSONL = _build_demo_jsonl()


def make_demo_prediction(gold_doc, seed=0, perfect=False):
    """离线演示：以金标为基础人为制造一些错误，用于展示评测指标（不调用大模型）。
    perfect=True 时输出完全正确的预测，便于演示"文档级 F1 为 1"的情形。"""
    if perfect:
        ents = [{"id": f"T{i + 1}", "type": e["type"], "text": e["text"],
                 "offset": e["offset"], "length": e["length"]}
                for i, e in enumerate(gold_doc["gold_entities"])]
        idmap = {e["text"].lower(): e["id"] for e in ents}
        assoc = []
        for a in gold_doc["gold_associations_resolved"]:
            eid = idmap.get(a["entity_text"].lower())
            if not eid:
                continue
            assoc.append({"id": f"A{len(assoc) + 1}", "patient_id": a["patient_id"],
                          "entity_id": eid, "entity_text": a["entity_text"],
                          "relation_type": a["relation_type"]})
        return {"entities": ents, "associations": assoc, "dropped": 0}

    ents = list(gold_doc["gold_entities"])
    pred_entities, seen = [], set()
    for i, e in enumerate(ents):
        # 故意漏掉每 7 个中的 1 个，模拟召回不足
        if i % 7 == 3:
            continue
        item = dict(e)
        # 故意偏移错 1 个字符，模拟边界不严
        if i % 5 == 2:
            item["offset"] = item["offset"] + 1
        key = (item["type"], item["offset"], item["length"])
        if key in seen:
            continue
        seen.add(key)
        pred_entities.append(item)
    # 故意多报一个症状
    pred_entities.append({"id": "TX", "type": "Symptom", "text": "咳嗽",
                          "offset": max(0, len(gold_doc["text"]) - 3), "length": 2})
    for i, e in enumerate(pred_entities):
        e["id"] = f"T{i + 1}"

    text2id = {e["text"].lower(): e["id"] for e in pred_entities}
    id2text = {e["id"]: e["text"] for e in pred_entities}
    assoc, seen_a = [], set()
    for a in gold_doc["gold_associations_resolved"]:
        if seed == 0 and len(assoc) >= 1:  # 故意漏掉部分关联
            break
        eid = text2id.get(a["entity_text"].lower())
        if not eid:
            continue
        key = (a["patient_id"], eid, a["relation_type"])
        if key in seen_a:
            continue
        seen_a.add(key)
        assoc.append({"id": f"A{len(assoc) + 1}", "patient_id": a["patient_id"],
                      "entity_id": eid, "entity_text": id2text[eid],
                      "relation_type": a["relation_type"]})
    return {"entities": pred_entities, "associations": assoc, "dropped": 0}

