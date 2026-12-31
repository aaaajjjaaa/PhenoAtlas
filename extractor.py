import os
import json
import re
import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(".env")

import vault
MODEL = os.getenv("DEEPSEEK_MODEL") or "deepseek-flash"
ENDPOINT = "https://api.deepseek.com/v1"

def create_client(key):
    return OpenAI(api_key=key,base_url=ENDPOINT,max_retries=1,timeout=90) if key else None

deepseek_client=create_client(vault.load(".") or os.getenv("DEEPSEEK_API_KEY",""))

def get_client_and_model(provider):
    if provider=="DeepSeek":
        return deepseek_client,MODEL
    return None,None

# ================= 提示词版本管理 =================
PROMPT_DIR = "prompt_versions"
if not os.path.exists(PROMPT_DIR):
    os.makedirs(PROMPT_DIR)


def get_prompt_path(lang="zh"):
    return os.path.join(PROMPT_DIR, f"best_prompt_{lang}.txt")


def load_current_prompt(lang="zh"):
    path = get_prompt_path(lang)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    return PROMPT_ZH if lang == "zh" else PROMPT_EN


def save_prompt(prompt, lang="zh"):
    with open(get_prompt_path(lang), "w", encoding="utf-8") as f:
        f.write(prompt)


# ================= 默认提示词（单花括号） =================
PROMPT_EN = """你是生物医学信息抽取专家。
请从下面文本中抽取实体和关系。
实体类型限定为：Phenotype（表型/症状）、Gene（基因）、Variant（变异）、Patient（患者）、Disease（疾病）。
关系类型限定为：suffer（患者-表型）、causes（基因-表型）、associated_with（其他关联）。
要求：
1. 只输出纯净的JSON字符串，不要包裹在```json和```之间，不要任何解释。
2. 格式如下：
{
  "entities": [{"text": "实体原文", "type": "Phenotype"}],
  "relations": [{"head": "头实体", "tail": "尾实体", "type": "suffer"}]
}
3. 实体text必须与原文完全一致。

文本：
{text}
"""

PROMPT_ZH = """你是中文医学信息抽取专家。
请从下面文本中抽取实体和关系。
实体类型限定为：表型、基因、变异、患者、疾病。
关系类型限定为：suffer（患者-表型）、causes（基因-表型）、associated_with（其他关联）。
要求：
1. 只输出纯净的JSON字符串，不要包裹在```json和```之间，不要任何解释。
2. 格式如下：
{
  "entities": [{"text": "实体原文", "type": "表型"}],
  "relations": [{"head": "头实体", "tail": "尾实体", "type": "suffer"}]
}
3. 实体text必须与原文完全一致。

文本：
{text}
"""


# ================= 核心调用函数 =================
def call_llm(text, provider, lang="en", max_retries=3, custom_prompt=None):
    client, model_name = get_client_and_model(provider)
    if not client:
        raise ValueError(f"未配置 {provider} 的API密钥")

    prompt_template = custom_prompt if custom_prompt else load_current_prompt(lang)
    if not custom_prompt:
        prompt_template = """请同时完成实体识别和关系抽取。对每条患者描述，逐项检查原文明示的表型。
患者明确表现出某一表型时，在 relations 中为该患者和该表型输出一条 suffer 关系。
例如 The child presented with fever and cough. 若患者实体为 child，必须分别给出
{"head":"child","tail":"fever","type":"suffer"} 和 {"head":"child","tail":"cough","type":"suffer"}。
每个 head 和 tail 必须与 entities 中某一项的 text 完全一致。忽略示例，仅读取下方正文。
区分患者与家属，否认、假设、未证实的表型不得建立 suffer 关系。不要仅凭同句出现推断因果。
""" + prompt_template
    prompt = prompt_template.replace("{text}", text)

    for attempt in range(max_retries):
        try:
            resp = client.chat.completions.create(
                model=model_name, extra_body={"thinking":{"type":"disabled"}},
                messages=[{"role": "user", "content": prompt}],
                temperature=0,
                timeout=60
            )
            content = resp.choices[0].message.content
            if not content:
                raise ValueError("API返回了空内容")
            return content
        except Exception as e:
            if attempt == max_retries - 1:
                raise e
            time.sleep(2 ** attempt)


def parse_json(s, original_text=""):
    """增加容错机制：即使 JSON 被截断，也能用正则表达式抢救出实体"""
    if not s:
        return {"entities": [], "relations": []}

    # 清洗 markdown
    s_clean = re.sub(r"```json|```", "", s, flags=re.IGNORECASE).strip()

    # 尝试提取完整的 JSON 块
    m = re.search(r"\{.*\}", s_clean, re.S)
    if not m:
        raise ValueError("模型未返回有效的 JSON")

    json_str = m.group()

    try:
        # 先尝试正常解析
        data = json.loads(json_str)
        data.setdefault("entities", [])
        data.setdefault("relations", [])
    except json.JSONDecodeError:
        # 如果解析失败（通常是截断），进入容错模式
        print("⚠️ JSON 被截断，启动容错模式，正则提取已生成的实体...")
        data = {"entities": [], "relations": []}

        # 用正则强行提取 entities
        entity_pattern = r'\{"text":\s*"([^"]+)",\s*"type":\s*"([^"]+)"\}'
        for match in re.finditer(entity_pattern, json_str):
            data["entities"].append({"text": match.group(1), "type": match.group(2)})

        # 用正则强行提取 relations
        relation_pattern = r'\{"head":\s*"([^"]+)",\s*"tail":\s*"([^"]+)",\s*"type":\s*"([^"]+)"\}'
        for match in re.finditer(relation_pattern, json_str):
            data["relations"].append({"head": match.group(1), "tail": match.group(2), "type": match.group(3)})

    # 补全位置信息
    if original_text:
        for e in data["entities"]:
            idx = original_text.find(e["text"])
            e["start"] = idx if idx != -1 else 0
            e["end"] = idx + len(e["text"]) if idx != -1 else 0
    return data


def merge_entities_and_relations(all_entities, all_relations):
    merged_entities = {}
    for e in all_entities:
        key = (e.get("text", "").strip(), e.get("type", ""))
        if key not in merged_entities:
            merged_entities[key] = {**e, "text": e.get("text", "").strip(), "type": e.get("type", ""),
                                    "start": e.get("start", 0), "end": e.get("end", 0)}
        else:
            merged_entities[key]["start"] = min(merged_entities[key]["start"], e.get("start", 0))
            merged_entities[key]["end"] = max(merged_entities[key]["end"], e.get("end", 0))

    seen_rel = set()
    merged_relations = []
    for r in all_relations:
        key = (r.get("head", "").strip(), str(r.get("tail") or r.get("entity") or "").strip(), r.get("type", ""))
        if key not in seen_rel:
            seen_rel.add(key)
            merged_relations.append(r)
    return list(merged_entities.values()), merged_relations


def chunk_text(text, lang="en"):
    """Preserve sentences and paragraphs. Worker count must not change model inputs."""
    limit = 2800 if lang == "zh" else 4200
    chunks, start = [], 0
    boundary = re.compile(r'[。！？\n]|[.?!](?=\s+|$)')
    while len(text)-start>limit:
        cut=start+limit
        ends=[m.end() for m in boundary.finditer(text, start, cut)]
        if ends and ends[-1]>start+limit//3:
            cut=ends[-1]
        else:
            # Allow an unusually long sentence to finish before forcing a split.
            near=boundary.search(text,cut,cut+500)
            if near:
                cut=near.end()
            else:
                spaces=[m.end() for m in re.finditer(r'[，；,;\s]',text[cut-500:cut])]
                if spaces: cut+=spaces[-1]-500
        if text[start:cut].strip(): chunks.append(text[start:cut])
        start=cut
    if text[start:].strip(): chunks.append(text[start:])
    return chunks


def extract_single(args):
    text_chunk, provider, lang, prompt_template = args
    time.sleep(0.5)
    try:
        raw = call_llm(text_chunk, provider, lang, custom_prompt=prompt_template)
        return parse_json(raw, text_chunk)
    except Exception as e:
        raise RuntimeError(f"{provider} 分段调用失败，请检查密钥、网络和额度") from e


def extract(text, provider="DeepSeek", num_threads=1, lang="en", prompt_template=None):
    """从文本中抽取实体与关系。prompt_template 可传入自定义提示词（用于竞赛模式等场景）。"""
    if not text.strip():
        return {"entities": [], "relations": []}

    client, _ = get_client_and_model(provider)
    if client is None:
        raise ValueError(f"请先配置 {provider} 的 API 密钥")

    chunks=chunk_text(text,lang)
    if len(chunks)==1:
        try:
            raw = call_llm(text, provider, lang, custom_prompt=prompt_template)
            parsed = parse_json(raw, text)
        except Exception as e:
            raise RuntimeError(f"{provider} 抽取失败，请检查密钥、网络和模型输出") from e
    else:
        tasks = [(chunk, provider, lang, prompt_template) for chunk in chunks]
        all_entities, all_relations = [], []
        with ThreadPoolExecutor(max_workers=max(1,min(num_threads,len(tasks)))) as executor:
            for res in executor.map(extract_single,tasks):
                all_entities.extend(res.get("entities", []))
                all_relations.extend(res.get("relations", []))
        parsed = {"entities": all_entities, "relations": all_relations}

    merged_ent, merged_rel = merge_entities_and_relations(parsed.get("entities", []), parsed.get("relations", []))
    for e in merged_ent:
        e["start"] = text.find(e["text"])
        e["end"] = e["start"] + len(e["text"])
    if not prompt_template:
        # Resolve harmless determiner differences only if the endpoint is unique.
        aliases = {}
        def alias(value):
            return re.sub(r'^(a|an|the)\s+', '', value.strip().casefold())
        for e in merged_ent:
            aliases.setdefault(alias(e['text']),set()).add(e['text'])
        for rel in merged_rel:
            for k in ('head','tail'):
                ref=rel.get(k)
                if not isinstance(ref,str): continue
                choices=aliases.get(alias(ref),set())
                if len(choices)==1:
                    rel[k]=next(iter(choices))
    return {"entities": merged_ent, "relations": merged_rel}


def translate_text(text, provider="DeepSeek"):
    client, model_name = get_client_and_model(provider)
    if not client: return "【演示模式】未能连接到API，无法翻译。"
    prompt = f"请将以下英文医学文献翻译成流畅、专业的中文。医学专有名词请保留英文原形。只输出翻译结果。\n\n{text}"
    try:
        resp = client.chat.completions.create(model=model_name, extra_body={"thinking":{"type":"disabled"}}, messages=[{"role": "user", "content": prompt}],
                                              temperature=0, timeout=60)
        return resp.choices[0].message.content
    except Exception as e:
        raise RuntimeError("翻译失败，请检查服务配置") from e


def generate_single_chunk(args):
    part_idx, total_parts, part_desc, base_prompt, target_len, provider = args
    client, model_name = get_client_and_model(provider)
    if not client: return f"【第{part_idx}部分】未能连接API。"
    prompt = f"""{base_prompt}
当前正在生成这篇文献的第 {part_idx} 部分（共 {total_parts} 部分）。
重点内容要求：{part_desc}
本节字数要求：约 {target_len} 个（字/单词）。**你必须写满这个字数，内容要极其详实，不要敷衍，不要省略任何细节。**
不要输出任何关于“第几部分”的说明，直接输出正文内容即可。"""
    try:
        resp = client.chat.completions.create(model=model_name, extra_body={"thinking":{"type":"disabled"}}, messages=[{"role": "user", "content": prompt}],
                                              temperature=0.7, timeout=120)
        return resp.choices[0].message.content
    except Exception as e:
        raise RuntimeError("分段生成失败") from e


def generate_test_article(word_count, provider="DeepSeek", num_threads=1, lang="en"):
    client, model_name = get_client_and_model(provider)
    if not client: return "【演示模式】未能连接API，无法生成测试文献。"
    adjusted_word_count = int(word_count * 1.8)
    if lang == "zh":
        base_prompt = f"请生成一篇完整的、连贯的中文医学病例报告。总字数需要达到约 {adjusted_word_count} 字。"
    else:
        base_prompt = f"Please generate a complete, coherent English biomedical case report. The total length should be about {adjusted_word_count} words."

    if num_threads <= 1 or word_count <= 500:
        prompt = base_prompt + f"\n必须包含：患者信息、临床表现（表型）、基因突变、诊断结果、讨论与结论。只输出文献正文，不要任何解释。"
        try:
            resp = client.chat.completions.create(model=model_name, extra_body={"thinking":{"type":"disabled"}}, messages=[{"role": "user", "content": prompt}],
                                                  temperature=0.7, timeout=120)
            return resp.choices[0].message.content
        except Exception as e:
            raise RuntimeError("生成失败，请检查服务配置") from e

    part_descriptions = [
        "文章标题、摘要和引言背景（介绍该疾病和基因的背景）",
        "详细的病例报告主体（描述患者的性别、年龄、主诉、临床症状、各项表型检查结果）",
        "基因检测结果与突变分析（描述检测到的基因和变异）",
        "讨论部分（结合文献探讨该表型与基因的关联）",
        "结论与临床启示"
    ]
    tasks = []
    words_per_part = adjusted_word_count // num_threads
    for i in range(num_threads):
        part_desc = part_descriptions[i % len(part_descriptions)]
        tasks.append((i + 1, num_threads, part_desc, base_prompt, words_per_part, provider))
    results = [""] * num_threads
    with ThreadPoolExecutor(max_workers=num_threads) as executor:
        futures = {executor.submit(generate_single_chunk, task): task[0] for task in tasks}
        for future in as_completed(futures):
            idx = futures[future] - 1
            results[idx] = future.result()
    return "\n\n".join(results)
