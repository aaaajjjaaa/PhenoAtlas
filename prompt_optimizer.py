import os
import json
import re
import time
from extractor import get_client_and_model
from dotenv import load_dotenv
from extractor import call_llm, parse_json, load_current_prompt, save_prompt

load_dotenv(".env")

PROMPT_DIR = "prompt_versions"
EVAL_SET_PATH = "eval_set.json"
FEEDBACK_PATH = "feedback.jsonl"


# ================= 文本规范化与匹配 =================
def normalize_text(t):
    """文本规范化：小写、去标点、去多余空格"""
    if not t:
        return ""
    t = t.lower().strip()
    t = re.sub(r"[^\w\s]", "", t)  # 去除标点
    t = re.sub(r"\s+", " ", t)  # 合并空格
    return t


def is_match(pred_text, expected_texts):
    """检查预测文本是否匹配期望文本组里的任一文本"""
    pred_norm = normalize_text(pred_text)
    if not pred_norm or len(pred_norm) < 3:
        return False

    for exp in expected_texts:
        exp_norm = normalize_text(exp)
        if not exp_norm or len(exp_norm) < 3:
            continue

        # 精确匹配
        if pred_norm == exp_norm:
            return True

        # 子串匹配：要求至少 5 个字符，且长度差不超过一半
        if len(pred_norm) >= 5 and len(exp_norm) >= 5:
            if pred_norm in exp_norm or exp_norm in pred_norm:
                shorter = min(len(pred_norm), len(exp_norm))
                longer = max(len(pred_norm), len(exp_norm))
                if shorter / longer >= 0.5:
                    return True
    return False


# ================= 评估函数（HPO ID 分组匹配） =================
def evaluate_prompt(prompt, eval_set, lang="zh", max_eval_items=None):
    """
    用给定提示词跑验证集，计算实体抽取的 F1 值。
    - 用 HPO ID 作为匹配单位（同一 HPO ID 下的所有文本视为同义）
    - 用宽松文本匹配（小写、去标点、子串）
    """
    tp, fp, fn = 0, 0, 0

    items = eval_set[:max_eval_items] if max_eval_items else eval_set

    for item in items:
        text = item["text"]
        expected_entities = item.get("expected_entities", [])
        if not expected_entities:
            continue

        # 按 HPO ID 分组（同一 HPO ID 的多个文本视为同义词）
        expected_by_hpo = {}
        for e in expected_entities:
            hpo = e.get("hpo_id", e.get("text", ""))
            if not hpo or hpo == "-1":
                hpo = e.get("text", "")  # 没有 HPO ID 就用文本作为 key
            if hpo not in expected_by_hpo:
                expected_by_hpo[hpo] = []
            expected_by_hpo[hpo].append(e.get("text", ""))

        try:
            # 强制使用 DeepSeek 做评估
            raw = call_llm(text, "DeepSeek", lang, custom_prompt=prompt)
            parsed = parse_json(raw, text)
            predicted = parsed.get("entities", [])
        except Exception as e:
            print(f"评估单条数据失败: {e}")
            continue

        # 匹配：每个预测实体找它所属的 HPO 组
        matched_hpo = set()
        for pred in predicted:
            pred_text = pred.get("text", "")
            matched = False
            for hpo, exp_texts in expected_by_hpo.items():
                if hpo in matched_hpo:
                    continue
                if is_match(pred_text, exp_texts):
                    matched_hpo.add(hpo)
                    matched = True
                    break
            if matched:
                tp += 1
            else:
                fp += 1

        # FN = 没被匹配到的 HPO 组数量
        fn += len(expected_by_hpo) - len(matched_hpo)

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0

    print(f"  [评估] TP={tp} FP={fp} FN={fn} | P={precision:.3f} R={recall:.3f} F1={f1:.3f}")
    return round(f1, 4)


# ================= 错误案例收集 =================
def collect_error_cases(prompt, eval_set, lang="zh", max_cases=8):
    """收集当前提示词在验证集上出错的案例"""
    error_cases = []

    for item in eval_set:
        text = item["text"]
        expected_entities = item.get("expected_entities", [])
        if not expected_entities:
            continue

        # 按 HPO ID 分组
        expected_by_hpo = {}
        for e in expected_entities:
            hpo = e.get("hpo_id", e.get("text", ""))
            if not hpo or hpo == "-1":
                hpo = e.get("text", "")
            if hpo not in expected_by_hpo:
                expected_by_hpo[hpo] = []
            expected_by_hpo[hpo].append(e.get("text", ""))

        try:
            raw = call_llm(text, "DeepSeek", lang, custom_prompt=prompt)
            parsed = parse_json(raw, text)
            predicted = parsed.get("entities", [])
        except Exception as e:
            continue

        # 计算漏抽和多抽
        matched_hpo = set()
        for pred in predicted:
            for hpo, exp_texts in expected_by_hpo.items():
                if hpo in matched_hpo:
                    continue
                if is_match(pred.get("text", ""), exp_texts):
                    matched_hpo.add(hpo)
                    break

        missed = [expected_by_hpo[h][0] for h in expected_by_hpo if h not in matched_hpo]
        pred_texts = [p.get("text", "") for p in predicted]

        # 只记录有错误的案例
        if missed or len(predicted) > len(expected_by_hpo) * 1.5:
            error_cases.append({
                "text": text[:500] + "...",  # 截断避免 Prompt 太长
                "expected_examples": list(expected_by_hpo.values())[:5],  # 只取前5组
                "predicted_examples": pred_texts[:10],
                "missed": missed[:5],  # 只取前5个漏抽
                "num_missed": len(missed)
            })

        if len(error_cases) >= max_cases:
            break

    return error_cases


# ================= 优化器大模型 =================
def generate_new_prompts(current_prompt, error_cases):
    """让大模型根据错误案例重写提示词"""
    client,model = get_client_and_model("DeepSeek")
    error_str = json.dumps(error_cases, ensure_ascii=False, indent=2)

    optimizer_prompt = f"""你是一个提示词优化专家。当前提示词在生物医学实体抽取任务中出现了以下错误：
{error_str}

当前提示词：
{current_prompt}

请分析错误原因（如漏抽、类型混淆、否定误判、缩写未识别等），生成3个改进版的提示词。
要求：
1. 保持原有的JSON输出格式不变。
2. 针对错误增加更明确的约束规则。
3. 特别加强：缩写识别（如 MODY）、同义表述、长实体识别。
4. 只输出3个提示词，每个提示词之间用 === 分隔。
不要任何解释。"""

    try:
        resp = client.chat.completions.create(
            model=model, extra_body={"thinking":{"type":"disabled"}},
            messages=[{"role": "user", "content": optimizer_prompt}],
            temperature=0.7,
            timeout=120
        )
        result = resp.choices[0].message.content
        candidates = [p.strip() for p in result.split("===") if p.strip()]
        return candidates[:3]
    except Exception as e:
        print(f"优化器生成失败: {e}")
        return []


# ================= 主优化循环 =================
def run_optimization_loop(eval_set, lang="zh", max_iterations=2, max_eval_items=3):
    """
    自动优化主循环
    - max_eval_items: 限制每次评估只用前N条数据（加速）
    """
    print(f"\n{'=' * 50}")
    print(f"开始提示词自动优化")
    print(f"验证集大小：{len(eval_set)} 条（评估时只用前 {max_eval_items} 条）")
    print(f"{'=' * 50}\n")

    current_prompt = load_current_prompt(lang)
    print("[初始评估]")
    best_f1 = evaluate_prompt(current_prompt, eval_set, lang, max_eval_items)
    history = [{"iteration": 0, "f1": best_f1, "status": "初始版本"}]

    for i in range(max_iterations):
        print(f"\n{'=' * 50}")
        print(f"第 {i + 1} 轮迭代")
        print(f"{'=' * 50}")

        # 收集错误
        error_cases = collect_error_cases(current_prompt, eval_set, lang, max_cases=5)
        print(f"收集到 {len(error_cases)} 条错误案例")

        if not error_cases:
            print("无错误，停止优化")
            history.append({"iteration": i + 1, "f1": best_f1, "status": "无错误，停止优化"})
            break

        # 生成候选
        candidates = generate_new_prompts(current_prompt, error_cases)
        print(f"生成 {len(candidates)} 个候选提示词")
        if not candidates:
            history.append({"iteration": i + 1, "f1": best_f1, "status": "生成候选失败"})
            break

        # 评估候选
        round_best_f1 = best_f1
        round_best_prompt = current_prompt
        for idx, cand in enumerate(candidates):
            print(f"\n[候选 {idx + 1} 评估]")
            f1 = evaluate_prompt(cand, eval_set, lang, max_eval_items)
            print(f"  候选 {idx + 1}: F1 = {f1}")
            if f1 > round_best_f1:
                round_best_f1 = f1
                round_best_prompt = cand

        # 更新最优
        if round_best_f1 > best_f1:
            best_f1 = round_best_f1
            current_prompt = round_best_prompt
            save_prompt(current_prompt, lang)
            print(f"\n✅ 本轮提升！新的最佳 F1 = {best_f1}")
            history.append({"iteration": i + 1, "f1": best_f1, "status": f"提升至 {best_f1}"})
        else:
            print(f"\n❌ 本轮无提升，最佳仍为 {best_f1}")
            history.append({"iteration": i + 1, "f1": best_f1, "status": "本轮无提升"})

    print(f"\n{'=' * 50}")
    print(f"优化结束，最终 F1 = {best_f1}")
    print(f"{'=' * 50}\n")
    return best_f1, current_prompt, history