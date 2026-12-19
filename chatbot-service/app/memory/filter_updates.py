"""Shared operations on shopping constraints from rules and structured output."""
import re

from app.retrieval.product.parser.query_parser import _without_terms, normalize_text


_FIELDS = {
    'mau': ('color_family',), 'mau sac': ('color_family',),
    'size': ('size',), 'kich co': ('size',), 'co': ('size',),
    'ngan sach': ('price_min', 'price_max'), 'gia': ('price_min', 'price_max'),
    'tran gia': ('price_max',), 'gia san': ('price_min',),
    'gioi tinh': ('gender',),
}
_LABEL = '|'.join(sorted(_FIELDS, key=len, reverse=True))
_RELEASE = re.compile(
    rf'\b(?:(?P<after>{_LABEL})\s+(?:(?:nao|gi|khac) cung duoc|bat ky|'
    rf'khong (?:quan trong|thanh van de))|'
    rf'(?:bo|go|xoa|khong can|khong gioi han)\s+(?:(?:gioi han|dieu kien|bo loc)\s+)?'
    rf'(?P<before>{_LABEL})(?=\s*(?:[,;.!?]|$|\b(?:nua|nhung|va|con|chi)\b)))\b'
)


def explicit_releases(message: str) -> tuple[set[str], str]:
    """Recognize a field being relaxed while leaving the rest of the utterance intact."""
    folded = normalize_text(message)
    matches = tuple(_RELEASE.finditer(folded))
    fields = {field for match in matches for field in _FIELDS[match['after'] or match['before']]}
    remainder = _without_terms(message, [match[0] for match in matches])
    if fields and not re.sub(r'[\W_]+', '', _RELEASE.sub(' ', folded)):
        remainder = ''
    return fields, remainder


def update_search_filters(data, changes, clear_fields):
    data.update(changes)
    for field in clear_fields:
        data[field] = None
    if 'color_family' in clear_fields:
        data.update(color=None, excluded_colors=[])
    if changes.get('color_family') is not None:
        color = changes['color_family']
        data['color'] = color
        data['excluded_colors'] = [value for value in data.get('excluded_colors', []) if value != color]
