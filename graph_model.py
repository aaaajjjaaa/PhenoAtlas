"""Build document-scoped entities, text mentions and explicit relations."""

from collections import defaultdict
from hashlib import sha256
import json
import re
import unicodedata


PUBLIC_SCOPE = 'public'
ENTITY_TYPES = {'患者': 'Patient', '表型': 'Phenotype', '疾病': 'Disease', '变异': 'Variant',
                '基因': 'Gene', '其他': 'Other'}
ENTITY_TYPES.update({name.casefold(): name for name in list(ENTITY_TYPES.values())})


def normalized(value):
    return ' '.join(unicodedata.normalize('NFKC', str(value or '')).casefold().split())


def canonical_type(value):
    return ENTITY_TYPES.get(normalized(value), str(value or '').strip() or 'Other')


def _stable_id(*values):
    return sha256(json.dumps(values, ensure_ascii=False).encode('utf-8')).hexdigest()


def extraction_scope(username):
    if not username:
        raise ValueError('An authenticated user is required')
    return 'user:' + _stable_id(username)


def extraction_source_id(record):
    return record.get('graph_source_id') or _stable_id(
        record.get('time', ''), record.get('text', ''), record.get('pmcid', ''), record.get('pmid', '')
    )


def _identifier(entity):
    return str(entity.get('identifier') or entity.get('hpo_id') or '').strip()


def _word_character(char):
    name = unicodedata.name(char, '')
    if name.startswith(('CJK ', 'HIRAGANA ', 'KATAKANA ', 'HANGUL ', 'BOPOMOFO ')):
        return False
    return char.isalnum() or char == '_' or unicodedata.category(char).startswith('M')


def _find_mentions(text, alias):
    # Lookahead keeps overlapping matches. CJK characters may adjoin a complete word without a space.
    literal = r'\s+'.join(re.escape(word) for word in alias.split())
    check_start, check_end = _word_character(alias[0]), _word_character(alias[-1])
    spans = []
    for match in re.finditer(rf'(?=({literal}))', text, re.I):
        start, end = match.span(1)
        if check_start and start > 0 and _word_character(text[start - 1]):
            continue
        if check_end and end < len(text) and _word_character(text[end]):
            continue
        spans.append((start, end))
    return spans


def _annotated_mentions(text, alias, annotation):
    offset = annotation.get('offset')
    if isinstance(offset, int) and offset >= 0:
        length = annotation.get('length')
        end = offset + (length if isinstance(length, int) and length > 0 else len(alias))
        if end <= len(text) and normalized(text[offset:end]) == normalized(alias):
            return [(offset, end)]
        if normalized(text[offset:offset + len(alias)]) == normalized(alias):
            return [(offset, offset + len(alias))]
        candidates = _find_mentions(text, alias)
        if candidates:
            return [min(candidates, key=lambda span: (abs(span[0] - offset), span[0]))]
    return []


def build_graph(text, entities, relations, *, scope, source_id, title='', annotated=False):
    document_id = _stable_id(scope, source_id)
    diagnostics = []
    normalized_entities = []
    identifiers = defaultdict(set)
    for entity in entities:
        alias = str(entity.get('text') or '').strip()
        identifier = _identifier(entity)
        if not alias and not identifier:
            continue
        kind = canonical_type(entity.get('type'))
        normalized_entities.append((entity, alias, kind, identifier))
        if identifier:
            identifiers[kind, normalized(alias)].add(normalized(identifier))

    nodes = {}
    mentions = {}
    endpoints = defaultdict(set)
    for entity, alias, kind, identifier in normalized_entities:
        name = normalized(alias)
        known_ids = identifiers[kind, name]
        standard = normalized(identifier) or (next(iter(known_ids)) if len(known_ids) == 1 else '')
        node_id = _stable_id(document_id, kind, 'identifier' if standard else 'text', standard or name)
        node = nodes.setdefault(node_id, {'id': node_id, 'label': alias or identifier,
                                          'type': kind, 'identifier': identifier, 'aliases': []})
        if identifier and not node['identifier']:
            node['identifier'] = identifier
        for ref in (name, standard):
            if ref:
                endpoints['', ref].add(node_id)
                endpoints[kind, ref].add(node_id)
        if alias and alias not in node['aliases']:
            node['aliases'].append(alias)
        if not alias:
            continue
        spans = _annotated_mentions(text, alias, entity) if annotated else _find_mentions(text, alias)
        if annotated and not spans:
            diagnostics.append(f'未找到实体标注位置：{alias}')
        for start, end in spans:
            mention_id = _stable_id(node_id, start, end)
            mentions[mention_id] = {'id': mention_id, 'node_id': node_id, 'start': start, 'end': end}

    edges = {}
    for relation in relations:
        head, tail = relation.get('head'), relation.get('tail')
        left = endpoints[relation.get('head_type', ''), normalized(head)]
        right = endpoints[relation.get('tail_type', ''), normalized(tail)]
        kind = str(relation.get('type') or '').strip()
        if len(left) != 1 or len(right) != 1 or not kind:
            diagnostics.append(f'无法解析关系：{head or "？"} → {tail or "？"}（{kind or "类型缺失"}）')
            continue
        start, end = next(iter(left)), next(iter(right))
        edge_id = _stable_id(start, end, kind)
        edges[edge_id] = {'id': edge_id, 'from': start, 'to': end, 'type': kind}

    return {
        'document': {'id': document_id, 'scope': scope, 'source_id': source_id,
                     'title': title, 'text': text, 'diagnostics': list(dict.fromkeys(diagnostics))},
        'nodes': list(nodes.values()),
        'mentions': sorted(mentions.values(), key=lambda m: (m['start'], -m['end'], m['node_id'])),
        'edges': list(edges.values()),
    }


def build_sample_graph(sample, source_id=''):
    parts = []
    cursor = 0
    for section in sample.get('full_text', []):
        content = section.get('text', '')
        separator = max(1, section.get('offset', cursor + 1) - cursor) if parts else section.get('offset', 0)
        parts.append('\n' * separator + content)
        cursor += separator + len(content)
    entities = list(sample.get('entities', []))
    for patient in sample.get('patient', []):
        patient_id = patient.get('patient_id')
        for mention in patient.get('mention') or [{}]:
            entities.append({**mention, 'type': 'Patient', 'identifier': patient_id})
    relations = [
        {'head': association.get('patient_id'), 'head_type': 'Patient', 'tail': phenotype,
         'tail_type': 'Phenotype', 'type': 'suffer'}
        for association in sample.get('association', []) for phenotype in association.get('phenotype', [])
    ]
    title = next((s['text'] for s in sample.get('full_text', []) if s.get('section_type') == 'TITLE'), '')
    return build_graph(''.join(parts), entities, relations, scope=PUBLIC_SCOPE,
                       source_id=str(sample.get('pmc_id') or sample.get('pmid') or source_id), title=title,
                       annotated=True)
