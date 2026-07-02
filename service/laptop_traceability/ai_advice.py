from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Callable
from urllib.request import Request, urlopen


Transport = Callable[[str, dict, dict[str, str], float], dict]


@dataclass(frozen=True)
class AdviceConfig:
    enabled: bool = False
    api_key: str = ""
    base_url: str = "https://api.deepseek.com"
    model: str = "deepseek-v4-flash"
    timeout: float = 30.0
    max_attempts: int = 1


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _parse_hours_from_duration(duration: str) -> float | None:
    """Extract approximate hours from strings like '约 247 小时' or '约 3 小时 20 分钟'."""
    if not duration:
        return None
    m = re.search(r"(\d+)\s*小时", duration)
    if m:
        return float(m.group(1))
    m = re.search(r"(\d+)\s*分钟", duration)
    if m:
        return float(m.group(1)) / 60
    return None


def build_template_advice(product: dict, record: dict, consumer_context: dict) -> dict:
    display_name = str(product.get("display_name") or "").strip()
    fruit_kind = str(product.get("fruit_kind") or record.get("kind") or "水果")
    variety = str(product.get("variety") or "").strip()
    origin = str(product.get("origin") or "").strip()
    batch_id = str(product.get("batch_id") or "").strip()
    product_story = str(product.get("product_story") or "").strip()
    consumer_traits = [
        str(item).strip()
        for item in (product.get("consumer_traits") or [])
        if str(item).strip()
    ]
    storage_profile = product.get("storage_profile") or {}
    room_temp_hours = storage_profile.get("room_temp_hours")
    cold_storage_days = storage_profile.get("cold_storage_days")
    ideal_temperature = str(storage_profile.get("ideal_temperature_c") or "").strip()
    humidity_note = str(storage_profile.get("humidity_note") or "").strip()
    temperature = consumer_context.get("temperature_c")
    humidity = consumer_context.get("humidity_percent")

    name = f"{variety}{fruit_kind}" if variety and variety not in fruit_kind else fruit_kind
    context_bits = [name]
    if origin:
        context_bits.append(origin)
    if batch_id:
        context_bits.append(batch_id)
    context_name = " / ".join(context_bits)
    if room_temp_hours:
        summary = f"{context_name}建议在常温 {room_temp_hours} 小时内优先食用。"
    else:
        summary = f"{context_name}建议尽快食用，未食用部分冷藏保存。"
    if temperature not in {None, ""}:
        try:
            if float(temperature) >= 28:
                summary = f"当前环境偏热，{summary}"
        except (TypeError, ValueError):
            pass
    consumer_tip = build_consumer_tip(
        display_name=display_name or name,
        fruit_kind=fruit_kind,
        variety=variety,
        origin=origin,
        product_story=product_story,
        consumer_traits=consumer_traits,
        harvest_duration=str(record.get("harvest_duration") or ""),
        transport_duration=str(record.get("transport_duration") or ""),
        city=str(consumer_context.get("city") or ""),
        temperature=temperature,
        humidity=humidity,
        ideal_temperature=ideal_temperature,
        room_temp_hours=room_temp_hours,
    )

    storage_advice = [
        "吃不完的单独密封后放入冰箱冷藏层。",
        "避免和香蕉、芒果等会催熟的水果混放。",
    ]
    if is_high_environment(temperature, high=28) or is_high_environment(humidity, high=70):
        storage_advice.append("当前环境偏热或偏湿时，不要长时间常温放置。")
    else:
        storage_advice.append("短时间常温放置时保持阴凉通风，避免阳光直射。")
    if cold_storage_days:
        storage_advice.append(shelf_life_advice(cold_storage_days))
    if humidity_note:
        storage_advice.append(humidity_note)
    storage_advice = storage_advice[:5]

    harvest_hours = _parse_hours_from_duration(str(record.get("harvest_duration") or ""))
    risk_notes = ["如果外观出现明显软烂、异味或渗液，不建议食用。"]
    if harvest_hours is not None and harvest_hours > 72:
        days = int(harvest_hours / 24)
        urgency = f"采收已超过 {days} 天，请务必检查外观和气味后再食用，发现异常立即丢弃。"
        risk_notes.insert(0, urgency)
        consumer_tip = f"注意：采收距今已超过 {days} 天，新鲜度下降明显。{consumer_tip}"
    elif harvest_hours is not None and harvest_hours > 24:
        consumer_tip = f"采收距今已超过 1 天，建议尽快食用。{consumer_tip}"

    return {
        "summary": summary,
        "best_before_advice": summary,
        "consumer_tip": consumer_tip,
        "consumer_tip_sections": [],
        "storage_advice": storage_advice,
        "risk_notes": risk_notes,
        "confidence": "low",
        "generated_by": "template_fallback",
        "generated_at": now_iso(),
    }


def build_consumer_tip(
    display_name: str,
    fruit_kind: str,
    variety: str,
    origin: str,
    product_story: str,
    consumer_traits: list[str],
    harvest_duration: str,
    transport_duration: str,
    city: str,
    temperature: object,
    humidity: object,
    ideal_temperature: str,
    room_temp_hours: object,
) -> str:
    storage_target = "冰箱冷藏层" if ideal_temperature else "阴凉或冷藏环境"
    if room_temp_hours:
        first_sentence = f"建议在 {room_temp_hours} 小时内食用，口感最佳。"
    else:
        first_sentence = "建议尽快食用，口感和水分保持更好。"
    if is_high_environment(temperature, high=28) or is_high_environment(humidity, high=70):
        environment_sentence = "当前环境不适合久放，拿到后先检查外观和气味。"
    else:
        environment_sentence = "食用前简单复查果面、气味和硬度。"
    return f"{first_sentence}未食用部分单独密封后放入{storage_target}，避免与会催熟的水果混放。{environment_sentence}"


def shelf_life_advice(cold_storage_days: object) -> str:
    return f"冷藏可保存约 {cold_storage_days} 天，建议尽早食用以保持口感。"


def is_high_environment(value: object, high: float) -> bool:
    if value in {None, ""}:
        return False
    try:
        return float(value) >= high
    except (TypeError, ValueError):
        return False


def build_consumer_tip_sections(
    product_name: str,
    trait_text: str,
    harvest_duration: str,
    transport_duration: str,
    city: str,
    temperature: object,
    humidity: object,
    ideal_temperature: str,
    room_temp_hours: object,
    cold_storage_days: object,
) -> list[dict[str, str]]:
    place = city or "您所在地"
    time_bits = []
    if harvest_duration:
        time_bits.append(f"采后时长{harvest_duration}")
    if transport_duration:
        time_bits.append(f"运输时间{transport_duration}")
    if not time_bits:
        time_bits.append("采后和运输时间待确认")
    storage_bits = []
    if room_temp_hours:
        storage_bits.append(f"常温 {room_temp_hours} 小时内优先食用")
    else:
        storage_bits.append("常温下尽快食用")
    if ideal_temperature:
        storage_bits.append(f"未食用部分转入 {ideal_temperature}°C 冷藏")
    else:
        storage_bits.append("未食用部分冷藏保存")
    if cold_storage_days:
        storage_bits.append(f"冷藏可保存约 {cold_storage_days} 天")
    return [
        {
            "title": "先看产品",
            "text": f"{product_name}，特点为{trait_text}。",
        },
        {
            "title": "看时间",
            "text": "，".join(time_bits) + "。",
        },
        {
            "title": "保存方式",
            "text": (
                f"{place}当前{environment_level_text('温度', temperature, high=28, low=8, unit='°C')}、"
                f"{environment_level_text('湿度', humidity, high=70, low=35, unit='%')}；"
                + "，".join(storage_bits)
                + "。"
            ),
        },
    ]


def environment_level_text(label: str, value: object, high: float, low: float, unit: str) -> str:
    if value in {None, ""}:
        return f"{label}待确认"
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return f"{label}待确认"
    if numeric >= high:
        level = "偏高"
    elif numeric <= low:
        level = "偏低"
    else:
        level = "适中"
    text_value = int(numeric) if numeric.is_integer() else numeric
    return f"{label}{level}（{text_value}{unit}）"


def default_transport(url: str, payload: dict, headers: dict[str, str], timeout: float) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(url, data=data, headers=headers, method="POST")
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


class AdviceGenerator:
    def __init__(self, config: AdviceConfig, transport: Transport | None = None):
        self.config = config
        self.transport = transport or default_transport

    def readiness(self) -> dict:
        missing_env_vars = []
        if not self.config.enabled:
            missing_env_vars.append("P17_AI_ADVICE_ENABLED")
        if not self.config.api_key:
            missing_env_vars.append("DEEPSEEK_API_KEY")
        return {
            "enabled": bool(self.config.enabled),
            "api_key_configured": bool(self.config.api_key),
            "base_url": self.config.base_url,
            "model": self.config.model,
            "timeout": self.config.timeout,
            "max_attempts": max(1, int(self.config.max_attempts or 1)),
            "ready_for_live_check": not missing_env_vars,
            "missing_env_vars": missing_env_vars,
        }

    def live_check(self) -> dict:
        readiness = self.readiness()
        if not readiness["ready_for_live_check"]:
            result = {
                "ok": False,
                "verified": False,
                "reason": "missing_configuration",
            }
            result.update(readiness)
            return result

        advice = self.generate(
            {
                "fruit_kind": "苹果",
                "variety": "红富士",
                "storage_profile": {
                    "room_temp_hours": 48,
                    "cold_storage_days": 7,
                    "ideal_temperature_c": "0-4",
                },
            },
            {"id": "deepseek-live-check", "complete_time": now_iso()},
            {"city": "上海", "temperature_c": 28, "humidity_percent": 75},
        )
        verified = advice.get("generated_by") == "deepseek"
        result = {
            "ok": verified,
            "verified": verified,
            "reason": "verified" if verified else "deepseek_not_verified",
            "generated_by": advice.get("generated_by", ""),
            "fallback_reason": advice.get("fallback_reason", ""),
            "summary": advice.get("summary", ""),
        }
        result.update(readiness)
        return result

    def generate(self, product: dict, record: dict, consumer_context: dict) -> dict:
        if not self.config.enabled or not self.config.api_key:
            return self._fallback(product, record, consumer_context, "disabled_or_missing_key")

        payload = self._request_payload(product, record, consumer_context)
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }
        url = self.config.base_url.rstrip("/") + "/chat/completions"

        last_reason = "deepseek_request_failed"
        for _ in range(max(1, int(self.config.max_attempts or 1))):
            try:
                response = self.transport(url, payload, headers, self.config.timeout)
                content = self._extract_content(response)
            except Exception:
                last_reason = "deepseek_request_failed"
                continue
            if not content:
                last_reason = "empty_model_content"
                continue
            try:
                advice = json.loads(content)
            except json.JSONDecodeError:
                last_reason = "invalid_model_json"
                continue
            if not isinstance(advice, dict):
                last_reason = "invalid_model_json"
                continue
            return self._normalize_model_advice(advice, product, record, consumer_context)

        return self._fallback(product, record, consumer_context, last_reason)

    def _request_payload(self, product: dict, record: dict, consumer_context: dict) -> dict:
        system_prompt = (
            "你是水果食用和储藏建议助手。只输出 JSON，不输出 Markdown。"
            "不要编造输入 JSON 中没有的产地、批次或品种。不要给医疗建议。"
            "使用中文短句，面向普通消费者，像朋友提醒一样简洁有温度。"
            "你的任务是结合采收时间、当前季节气候、消费者所在地环境，给出有针对性的增量建议："
            "1）具体的最佳食用窗口（几小时/几天内口感最佳）；"
            "2）当前季节和温湿度下的特殊注意事项（夏季高温强调时效性，冬季可适当延长）；"
            "3）这个品种独有的口感变化预判（如'再放一天可能变粉/变软/失去脆度'）；"
            "4）结合采后天数判断紧迫程度——超过24小时提醒新鲜度风险，超过3天强烈建议检查后再食用。"
            "如果采后时长已远超常温安全窗口，不要给'避免超过X小时常温放置'这种建议，直接建议检查外观气味后决定。"
            "consumer_tip 应该是 2-3 句直接的行动建议，不以'当前产品为XX'开头，要有具体的口感描述和行动指引。"
            "示例：'趁现在吃最脆最甜，冷藏超过两天甜度会下降。吃不完用保鲜袋单独包好放冷藏层，远离香蕉芒果。'"
            "storage_advice 给 3-5 条，覆盖品种口感保持、当季温度风险、冷藏方式和食用窗口。"
            "risk_notes 给 1-3 条，结合当前季节和环境温湿度提醒具体风险。"
            'JSON 格式：{"summary":"一句话总结","best_before_advice":"最佳食用期",'
            '"consumer_tip":"2-3句行动建议",'
            '"storage_advice":["条目1","条目2"],'
            '"risk_notes":["风险1"],"confidence":"medium/high"}'
        )
        record_package_time = str(
            record.get("package_time")
            or record.get("complete_time")
            or ""
        ).strip()
        product_payload = dict(product)
        if record_package_time:
            product_payload["package_time"] = record_package_time
        else:
            product_payload.pop("package_time", None)
        user_payload = {
            "product": product_payload,
            "record": {
                "id": record.get("id", ""),
                "upload_time": record.get("upload_time", ""),
                "harvest_time": record.get("harvest_time", ""),
                "complete_time": record.get("complete_time", ""),
                "package_time": record_package_time,
                "last_scan_time": record.get("last_scan_time", ""),
                "harvest_duration": record.get("harvest_duration", ""),
                "transport_duration": record.get("transport_duration", ""),
            },
            "consumer_context": self._enrich_consumer_context(consumer_context, record),
        }
        return {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.45,
        }

    def _enrich_consumer_context(self, consumer_context: dict, record: dict) -> dict:
        ctx = dict(consumer_context)
        now = datetime.now()
        ctx["scan_date"] = now.strftime("%Y-%m-%d")
        month = now.month
        if month in (3, 4, 5):
            ctx["season"] = "春季"
        elif month in (6, 7, 8):
            ctx["season"] = "夏季"
        elif month in (9, 10, 11):
            ctx["season"] = "秋季"
        else:
            ctx["season"] = "冬季"
        harvest_time = str(record.get("harvest_time") or "").strip()
        if harvest_time:
            try:
                ht = datetime.fromisoformat(harvest_time.replace("Z", "+00:00").replace("+00:00", ""))
                delta = now - ht
                ctx["days_since_harvest"] = round(delta.total_seconds() / 86400, 1)
            except (ValueError, TypeError):
                pass
        return ctx

    def _extract_content(self, response: dict) -> str:
        choices = response.get("choices") or []
        if not choices:
            return ""
        message = choices[0].get("message") or {}
        return str(message.get("content") or "").strip()

    def _normalize_model_advice(
        self,
        advice: dict,
        product: dict | None = None,
        record: dict | None = None,
        consumer_context: dict | None = None,
    ) -> dict:
        result = {
            "summary": str(advice.get("summary") or ""),
            "best_before_advice": str(advice.get("best_before_advice") or ""),
            "consumer_tip": str(advice.get("consumer_tip") or ""),
            "consumer_tip_sections": self._tip_sections(advice.get("consumer_tip_sections")),
            "storage_advice": self._string_list(advice.get("storage_advice")),
            "risk_notes": self._string_list(advice.get("risk_notes")),
            "confidence": str(advice.get("confidence") or "medium"),
            "generated_by": "deepseek",
            "generated_at": now_iso(),
        }
        if not result["summary"]:
            result["summary"] = result["best_before_advice"] or "建议尽快食用，未食用部分冷藏保存。"
        if not result["best_before_advice"]:
            result["best_before_advice"] = result["summary"]
        if not result["consumer_tip"]:
            result["consumer_tip"] = result["summary"]
        if not result["storage_advice"]:
            result["storage_advice"] = ["未食用时建议冷藏保存。"]
        if not result["risk_notes"]:
            result["risk_notes"] = ["如果外观出现明显软烂、异味或渗液，不建议食用。"]
        return result

    def _string_list(self, value: object) -> list[str]:
        if isinstance(value, list):
            return [str(item) for item in value if str(item).strip()]
        if value:
            return [str(value)]
        return []

    def _tip_sections(self, value: object) -> list[dict[str, str]]:
        if not isinstance(value, list):
            return []
        sections = []
        for item in value:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            text = str(item.get("text") or "").strip()
            if title and text:
                sections.append({"title": title, "text": text})
        return sections

    def _fallback(self, product: dict, record: dict, consumer_context: dict, reason: str) -> dict:
        advice = build_template_advice(product, record, consumer_context)
        advice["fallback_reason"] = reason
        return advice
