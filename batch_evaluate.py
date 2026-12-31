import os
import json
import time
from extractor import extract

BATCH_TEXTS = "batch_texts.json"
OUTPUT_FILE = "batch_test_results.json"


def prepare_test_data():
    """把 test_data/ 下的 JSON 合并成 eval_set.json 和 batch_texts.json"""
    TEST_DATA_DIR = "test_data"
    if not os.path.exists(TEST_DATA_DIR):
        return 0, "未找到 test_data/ 文件夹"

    eval_set = []
    batch_texts = []
    files = [f for f in os.listdir(TEST_DATA_DIR) if f.endswith(".json")]

    for fname in files:
        path = os.path.join(TEST_DATA_DIR, fname)
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue

        # 拼接 full_text
        parts = []
        for section in data.get("full_text", []):
            text = section.get("text", "").strip()
            if text:
                parts.append(text)
        full_text = "\n\n".join(parts)
        if not full_text.strip():
            continue

        # 去重实体
        seen = set()
        expected_entities = []
        for e in data.get("entities", []):
            key = (e.get("text", "").strip(), e.get("type", ""))
            if key not in seen and key[0]:
                seen.add(key)
                expected_entities.append({
                    "text": e["text"].strip(),
                    "type": e["type"],
                    "hpo_id": e.get("identifier", "")
                })

        eval_set.append({
            "pmc_id": data.get("pmc_id", fname),
            "text": full_text,
            "expected_entities": expected_entities
        })
        batch_texts.append({
            "pmc_id": data.get("pmc_id", fname),
            "text": full_text,
            "expected_entities": expected_entities
        })

    with open("eval_set.json", "w", encoding="utf-8") as f:
        json.dump(eval_set, f, ensure_ascii=False, indent=2)
    with open(BATCH_TEXTS, "w", encoding="utf-8") as f:
        json.dump(batch_texts, f, ensure_ascii=False, indent=2)

    return len(eval_set), "success"


def evaluate_one(predicted, expected):
    """计算单条数据的P/R/F1"""
    pred_set = set((e["text"].strip().lower(), e["type"]) for e in predicted)
    exp_set = set((e["text"].strip().lower(), e["type"]) for e in expected)

    tp = len(pred_set & exp_set)
    fp = len(pred_set - exp_set)
    fn = len(exp_set - pred_set)

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0

    return {
        "tp": tp, "fp": fp, "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "missed": list(exp_set - pred_set),
        "extra": list(pred_set - exp_set)
    }


def run_batch_evaluate(provider="DeepSeek", lang="en", progress_callback=None):
    """
    批量评估主函数。
    progress_callback(current, total, pmc_id, f1) 用于给UI传递进度。
    """
    if not os.path.exists(BATCH_TEXTS):
        return None, "请先运行 prepare_test_data() 生成 batch_texts.json"

    with open(BATCH_TEXTS, "r", encoding="utf-8") as f:
        batch = json.load(f)

    results = []
    total_tp, total_fp, total_fn = 0, 0, 0
    total = len(batch)

    for idx, item in enumerate(batch):
        pmc_id = item["pmc_id"]
        text = item["text"]
        expected = item["expected_entities"]

        start = time.time()
        try:
            result = extract(text, provider=provider, num_threads=1, lang=lang)
            predicted = result.get("entities", [])
            elapsed = round(time.time() - start, 2)

            metrics = evaluate_one(predicted, expected)
            total_tp += metrics["tp"]
            total_fp += metrics["fp"]
            total_fn += metrics["fn"]

            results.append({
                "pmc_id": pmc_id,
                "elapsed": elapsed,
                "num_expected": len(expected),
                "num_predicted": len(predicted),
                "metrics": metrics,
                "predicted_entities": predicted,
                "expected_entities": expected
            })

            if progress_callback:
                progress_callback(idx + 1, total, pmc_id, metrics["f1"])
        except Exception as e:
            results.append({"pmc_id": pmc_id, "error": str(e)})
            if progress_callback:
                progress_callback(idx + 1, total, pmc_id, 0)

    total_precision = total_tp / (total_tp + total_fp) if (total_tp + total_fp) > 0 else 0
    total_recall = total_tp / (total_tp + total_fn) if (total_tp + total_fn) > 0 else 0
    total_f1 = 2 * total_precision * total_recall / (total_precision + total_recall) if (
                                                                                                    total_precision + total_recall) > 0 else 0

    summary = {
        "provider": provider,
        "lang": lang,
        "num_files": len(results),
        "total_tp": total_tp,
        "total_fp": total_fp,
        "total_fn": total_fn,
        "overall_precision": round(total_precision, 4),
        "overall_recall": round(total_recall, 4),
        "overall_f1": round(total_f1, 4),
        "details": results
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    return summary, "success"