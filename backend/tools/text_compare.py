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
        return ToolResult(status='needs_input',tool='compare_documents',warnings=['、'.join(label for label,value in [('材料一',a),('材料二',b)] if not value)+'没有可用的已解析正文，未执行文本比对'],coverage={'missing_text_sides':[side for side,value in [('a',a),('b',b)] if not value]})
    if not templates:
        return ToolResult(status='needs_input',tool='compare_documents',warnings=['请指定已确认的招标模板后再比较'])
    source_inputs={'a':a,'b':b,'templates':templates}
    prepared={side:prepare_text(items) for side,items in source_inputs.items()}
    if any(not prepared[side]['runs'] for side in source_inputs):
        return ToolResult(status='needs_input',tool='compare_documents',warnings=['、'.join({'a':'材料一','b':'材料二','templates':'招标模板'}[side] for side in source_inputs if not prepared[side]['runs'])+'没有可用的已解析正文，未执行文本比对'],coverage={'missing_text_sides':[side for side in source_inputs if not prepared[side]['runs']],'normalization_version':next(iter(prepared.values()))['normalization_version'],'source_exclusions':{k:p['exclusions'] for k,p in prepared.items()}})
    from .text_dense import compare_grouped
    return compare_grouped(a,b,templates,revision,prepared,source_inputs)
