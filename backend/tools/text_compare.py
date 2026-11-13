"""Canonical source-bound comparison with lossless grouped positional results."""
from .text_sources import normalize,prepare_text
from .text_exact import maximal_matches
from .contracts import ToolResult

MIN_MATCH=30

def intervals(text,other):
    """Explicit exhaustive expansion for small oracle/compatibility consumers."""
    return list(maximal_matches(text,other))

def compare_documents(a,b,templates=(),revision=0):
    if not a or not b:
        return ToolResult(status='needs_input',tool='compare_documents',warnings=['需要两份已解析材料'])
    if not templates:
        return ToolResult(status='needs_input',tool='compare_documents',warnings=['请指定已确认的招标模板后再比较'])
    source_inputs={'a':a,'b':b,'templates':templates}
    prepared={side:prepare_text(items) for side,items in source_inputs.items()}
    if any(not prepared[side]['runs'] for side in source_inputs):
        return ToolResult(status='needs_input',tool='compare_documents',warnings=['投标材料或模板缺少可用文本'],coverage={'normalization_version':next(iter(prepared.values()))['normalization_version'],'source_exclusions':{k:p['exclusions'] for k,p in prepared.items()}})
    from .text_dense import compare_grouped
    return compare_grouped(a,b,templates,revision,prepared,source_inputs)
