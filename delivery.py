def generate_delivery_json(text, pmc_id, pmid, entities, relations):
    """生成导师要求的标注格式JSON"""
    patient_ents = [e for e in entities if e.get("type") in ["Patient", "患者"]]
    patients = []
    patient_map = {}
    for idx, p in enumerate(patient_ents):
        pid = f"P{idx + 1}"
        patient_map[p["text"]] = pid
        patients.append({
            "patient_id": pid,
            "mention": [{"text": p["text"], "offset": p.get("start", 0), "length": len(p["text"])}]
        })

    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    full_text = []
    offset = 0
    for para in paragraphs:
        offset = text.index(para, offset)
        lower = para.lower()
        if lower.startswith("introduction"):
            stype = "INTRO"
        elif lower.startswith("case") or lower.startswith("background"):
            stype = "CASE"
        elif lower.startswith("discussion"):
            stype = "DISCUSS"
        elif len(para) < 200 and "\n" not in para:
            stype = "TITLE"
        else:
            stype = "ABSTRACT"
        full_text.append({"section_type": stype, "type": "paragraph", "offset": offset, "text": para})
        offset += len(para)

    output_entities = []
    for e in entities:
        output_entities.append({
            "identifier": e.get("hpo_id") or e.get("identifier",""),
            "type": e.get("type", ""),
            "offset": e.get("start", 0),
            "length": len(e.get("text", "")),
            "text": e.get("text", ""),
            "note": None
        })

    association = []
    for ptext, pid in patient_map.items():
        phenotypes = []
        for r in relations:
            if r.get("head") == ptext and r.get("type") in ["suffer", "患者-表型"]:
                tail_text = r.get("tail", "")
                hpo_id = next((e.get("hpo_id") or e.get("identifier","") for e in entities if e["text"] == tail_text), "")
                phenotypes.append(hpo_id if hpo_id else tail_text)
        association.append({"patient_id": pid, "phenotype": phenotypes})

    return {
        "pmc_id": pmc_id, "pmid": pmid,
        "patient": patients, "full_text": full_text,
        "entities": output_entities, "association": association
    }

