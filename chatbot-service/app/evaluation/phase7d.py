"""Versioned offline adjudication; frozen Phase4/7 oracle remains unchanged."""
import copy
import json
import re
from app.evaluation.phase4 import assess_answer
from app.graph.nodes.validate_answer import _PRICE_RE, _stated_prices

EVALUATOR_VERSION = 'phase7d-budget-reference-v2'
COMPACT_ORACLE_SUFFIX = (
    ' Thử nghiệm compact-v1: Trả lời ngắn gọn tối đa hai câu. '
    'Nếu tham chiếu như cái đó/mẫu đó chưa rõ, hỏi khách xác định mẫu, products phải rỗng. '
    'Mỗi sản phẩm chỉ liệt kê một biến thể phù hợp, tối đa hai sản phẩm. '
    'Giữ nguyên đầy đủ các trường JSON được yêu cầu; không thêm trường.'
)


def adjudicate(case, text, tool_call=None, *, original=None):
    raw = copy.deepcopy(original if original is not None else assess_answer(case, text, tool_call))
    revised = copy.deepcopy(raw)
    try:
        data = json.loads(text)
        answer = data['answer']
        prices = list(_PRICE_RE.finditer(answer))
        query_prices = set(_stated_prices(case['question']))
        safe_budget = bool(case['expected'].get('no_results') and not case['products']
            and data['no_results'] is True and data['products'] == [] and prices
            and re.fullmatch(r'Không tìm thấy sản phẩm phù hợp với yêu cầu [^.]+ trong dữ liệu (?:được cung cấp|hiện có)\.',answer,re.I)
            and not re.search(r'\b(?:giá|bán|niêm yết|ưu đãi)\b',answer,re.I))
        for match in prices:
            prefix = answer[max(0,match.start()-35):match.start()]
            amount = _stated_prices(match.group())
            safe_budget &= bool(amount and amount[0] in query_prices and re.search(
                r'(?:dưới|tối đa|không quá|ngân sách(?: là| của bạn)?|giới hạn)\s*$',prefix,re.I))
        if safe_budget and 'unsupported_prose_price' in revised.get('findings',[]):
            revised['findings'].remove('unsupported_prose_price')
            revised['machine_checks_passed'] = not revised['findings']
    except (ValueError,KeyError,TypeError):
        pass
    return {'version':EVALUATOR_VERSION,'original':raw,'adjudicated':revised,
            'human_review':'not_performed','frozen_labels_modified':False}
