from __future__ import annotations


METHOD = "batch_constrained_visual_match"


def match_product(photo_bytes_list: list[bytes], products: list[dict]) -> dict:
    candidates = [dict(product) for product in products if product.get("product_tag_id")]
    if not candidates:
        return {
            "method": METHOD,
            "suggested_product_tag_id": "",
            "confidence": 0.0,
            "requires_operator_confirmation": True,
            "alternatives": [],
        }

    text = _photo_text(photo_bytes_list)
    scored = []
    for product in candidates:
        score = _score_product(text, product)
        scored.append(
            {
                "product_tag_id": str(product.get("product_tag_id")),
                "confidence": score,
            }
        )
    scored.sort(key=lambda item: item["confidence"], reverse=True)
    top = scored[0]
    return {
        "method": METHOD,
        "suggested_product_tag_id": top["product_tag_id"],
        "confidence": top["confidence"],
        "requires_operator_confirmation": top["confidence"] < 0.80,
        "alternatives": scored,
    }


def _photo_text(photo_bytes_list: list[bytes]) -> str:
    chunks = []
    for data in photo_bytes_list:
        if isinstance(data, bytes):
            chunks.append(data.decode("utf-8", errors="ignore"))
        else:
            chunks.append(str(data))
    return " ".join(chunks).lower()


def _score_product(text: str, product: dict) -> float:
    score = 0.18
    visual_profile = product.get("visual_profile") or {}
    dominant_color = str(visual_profile.get("dominant_color") or "").strip().lower()
    if dominant_color and dominant_color in text:
        score += 0.42

    aliases = [
        product.get("fruit_kind", ""),
        product.get("variety", ""),
        product.get("display_name", ""),
    ]
    aliases.extend(visual_profile.get("kind_aliases") or [])
    matched_aliases = 0
    for alias in aliases:
        alias_value = str(alias).strip().lower()
        if alias_value and alias_value in text:
            matched_aliases += 1
    score += min(0.41, matched_aliases * 0.22)
    return round(max(0.0, min(0.95, score)), 2)
