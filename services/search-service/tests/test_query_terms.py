from app.services.query_terms import keyword_query


def test_conversational_query_keeps_the_named_product_terms():
    assert keyword_query("Tôi muốn tìm áo bóng đá Argentina") == "argentina"
    assert keyword_query("Cho mình xem giày Nike Mercurial") == "nike mercurial"


def test_short_model_names_and_generic_queries_are_not_lost():
    assert keyword_query("Argentina") == "Argentina"
    assert keyword_query("On Running") == "On Running"
    assert keyword_query("SEED-BOOT-RED-43") == "SEED-BOOT-RED-43"
    assert keyword_query("Tôi muốn mua giày chạy bộ") == "giày chạy bộ"
    assert keyword_query("Tôi muốn mua giày") == "giày"
