from __future__ import annotations

import re

from app.retrieval.knowledge.retrieve.knowledge_retriever import retrieve
from app.retrieval.knowledge.formatter.knowledge_formatter import format_results
from app.retrieval.product.parser.query_parser import normalize_text
from app.schemas.knowledge import KnowledgeSearchResult
from app.observability.trace_logger import get_logger

logger = get_logger(__name__)

_LIMIT = 3
PAYMENT_METHOD_PATTERN = (
    r"\b(?:vnpay|momo|zalopay|vietqr|cod)\b|\b(?:phuong thuc|hinh thuc|cach) thanh toan\b"
    r"|\bthanh toan (?:bang|the nao|nhu the nao)\b"
    r"|\b(?:tra(?: tien)?|thanh toan) (?:sau )?(?:khi|luc) nhan(?: hang)?\b"
)


def policy_sections(text: str) -> list[tuple[str, str]]:
    """Map explicit policy questions to sections in the approved shop corpus."""
    sections = []
    if re.search(r"\b(?:hotline|lien he (?:shop|ho tro)|so dien thoai cua shop)\b", text):
        sections.append(("faq.md", "Liên hệ hỗ trợ và hotline"))
    if re.search(r"\b(?:kiem hang|don vi van chuyen|giao lai)\b", text):
        sections.append(("shipping-policy.md", "Kiểm hàng và đơn vị vận chuyển"))
    if re.search(r"\b(?:ma van don|theo doi van chuyen|trang thai van chuyen)\b", text):
        sections.append(("shipping-policy.md", "Kiểm tra trạng thái vận chuyển"))
    if re.search(r"\b(?:phi|tien) (?:ship|giao hang|van chuyen)\b|\b(?:ship|giao hang) (?:bao nhieu|het bao nhieu)(?! ngay)\b", text):
        sections.append(("shipping-policy.md", "Phí giao hàng"))
    if re.search(r"\b(?:thoi gian giao|lich giao hang|giao hoa toc|ship gap)\b", text) or (
        re.search(r"\b(?:ship|giao hang|nhan hang|van chuyen)"
                  r"(?: (?:ve|den|toi|o)(?: (?!va\b|hoac\b|con\b|roi\b)\w+){1,6}?)?"
                  r"(?: (?:mat|can|khoang|trong))? (?:may ngay|bao nhieu ngay|bao lau|khi nao|ngay nao)\b", text)
    ):
        sections.append(("shipping-policy.md", "Thời gian giao hàng"))
    if re.search(r"\bdoi (?:sang )?(?:size|co|kich co)\b", text) and re.search(
        r"\b(?:duoc|chinh sach|thu tuc|quy trinh|gui|phi|khong vua|mac chat|mac rong)\b", text
    ):
        sections.append(("return-policy.md", "Đổi size và các phương thức khác"))
    if re.search(r"\b(?:phi (?:gui|ship)(?: hang)? (?:tra|lai)|phi tra hang|gui hang ve|gui tra)\b", text):
        sections.append(("return-policy.md", "Quy trình trả hàng"))
    elif re.search(r"\b(?:doi tra|tra hang)\b", text):
        section = "Thời hạn đổi trả" if re.search(r"\b(?:ngay|bao lau|thoi han)\b", text) else "Điều kiện đổi trả"
        sections.append(("return-policy.md", section))
    if re.search(r"\b(?:vietqr|ma qr|chuyen khoan|thanh toan)\b", text) and re.search(r"\b(?:het han|chuyen sai|chuyen muon|sai so tien|sai noi dung)\b", text):
        sections.append(("payment-policy.md", "Thanh toán hết hạn hoặc chuyển sai"))
    elif re.search(PAYMENT_METHOD_PATTERN, text):
        sections.append(("payment-policy.md", "Phương thức thanh toán"))
    return sections


def search(query: str, limit: int = _LIMIT) -> KnowledgeSearchResult:
    """
    Knowledge retrieval pipeline (Phase 4):
      retrieve (keyword match) → format
    Synchronous — no DB, file-based corpus loaded in memory.
    """
    logger.info(f"knowledge_search | query={query!r}")

    sections = policy_sections(normalize_text(query))
    chunks = retrieve(query, limit=limit, sections=sections)

    if not chunks:
        logger.info(f"knowledge_search | no_results query={query!r}")

    result = format_results(chunks, query)
    logger.info(f"knowledge_search | total={result.total}")
    return result
