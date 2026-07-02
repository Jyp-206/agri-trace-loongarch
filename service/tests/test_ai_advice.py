import unittest
import json

from laptop_traceability.ai_advice import AdviceConfig, AdviceGenerator, build_template_advice


def json_text(value):
    return json.dumps(value, ensure_ascii=False)


def fake_transport_success(url, payload, headers, timeout):
    return {
        "choices": [
            {
                "message": {
                    "content": (
                        '{"summary":"建议当天食用",'
                        '"best_before_advice":"24小时内口感最佳",'
                        '"storage_advice":["冷藏"],'
                        '"risk_notes":["明显变质不食用"],'
                        '"confidence":"medium"}'
                    )
                }
            }
        ]
    }


def fake_transport_malformed(url, payload, headers, timeout):
    return {"choices": [{"message": {"content": "not-json"}}]}


class AdviceGeneratorTest(unittest.TestCase):
    def test_template_fallback_has_required_fields(self):
        advice = build_template_advice(
            {
                "fruit_kind": "苹果",
                "variety": "红富士",
                "origin": "山东烟台",
                "batch_id": "A20260517",
                "storage_profile": {"room_temp_hours": 48, "ideal_temperature_c": "0-4"},
            },
            {"id": "R1", "complete_time": "2026-05-17T20:00:00"},
            {"temperature_c": 28},
        )

        self.assertEqual(advice["generated_by"], "template_fallback")
        self.assertIn("summary", advice)
        self.assertIn("红富士", advice["summary"])
        self.assertIn("山东烟台", advice["summary"])
        self.assertIn("storage_advice", advice)
        self.assertTrue(advice["storage_advice"])
        self.assertTrue(any("冷藏" in item for item in advice["storage_advice"]))
        self.assertFalse(
            any("品种" in item or "红富士" in item for item in advice["storage_advice"])
        )
        self.assertIn("risk_notes", advice)

    def test_template_advice_consumer_tip_is_incremental_not_fact_repeat(self):
        advice = build_template_advice(
            {
                "display_name": "烟台红富士苹果 A 批次",
                "fruit_kind": "苹果",
                "variety": "红富士",
                "origin": "山东烟台",
                "product_story": "烟台红富士苹果果肉脆甜，适合冷藏保持口感。",
                "consumer_traits": ["脆甜", "高温下容易软化"],
                "storage_profile": {"room_temp_hours": 48, "ideal_temperature_c": "0-4"},
            },
            {"transport_duration": "约 16 小时", "last_scan_time": "2026-05-18T13:00:00"},
            {"city": "上海市", "temperature_c": 29, "humidity_percent": 72},
        )

        self.assertIn("consumer_tip", advice)
        self.assertFalse(advice["consumer_tip"].startswith("当前产品为"))
        self.assertNotIn("烟台红富士苹果", advice["consumer_tip"])
        self.assertNotIn("上海市", advice["consumer_tip"])
        self.assertNotIn("约 16 小时", advice["consumer_tip"])
        self.assertNotIn("29", advice["consumer_tip"])
        self.assertNotIn("72", advice["consumer_tip"])
        self.assertIn("冷藏", advice["consumer_tip"])

    def test_template_advice_keeps_api_key_but_merges_incremental_tips_into_storage_advice(self):
        advice = build_template_advice(
            {
                "display_name": "烟台红富士苹果 A 批次",
                "fruit_kind": "苹果",
                "variety": "红富士",
                "origin": "山东烟台",
                "consumer_traits": ["脆甜", "高温下容易软化"],
                "storage_profile": {
                    "room_temp_hours": 24,
                    "cold_storage_days": 7,
                    "ideal_temperature_c": "0-4",
                },
            },
            {
                "harvest_duration": "约 6 小时",
                "transport_duration": "约 2 小时 30 分钟",
            },
            {"city": "西安市", "temperature_c": 21, "humidity_percent": 69},
        )

        self.assertIn("consumer_tip_sections", advice)
        self.assertEqual([], advice["consumer_tip_sections"])
        self.assertGreaterEqual(len(advice["storage_advice"]), 3)
        self.assertLessEqual(len(advice["storage_advice"]), 5)
        combined = " ".join([advice["consumer_tip"], *advice["storage_advice"]])
        self.assertIn("冷藏可保存约 7 天", combined)
        self.assertIn("单独", combined)
        self.assertNotIn("烟台红富士苹果 A 批次", combined)
        self.assertNotIn("山东烟台", combined)
        self.assertNotIn("采后时长约 6 小时", combined)
        self.assertNotIn("运输时间约 2 小时 30 分钟", combined)
        self.assertNotIn("温度 21", combined)
        self.assertNotIn("湿度 69", combined)
        self.assertNotIn("食用完毕", combined)
        self.assertNotIn("保质期", combined)

    def test_template_advice_does_not_repeat_harvest_elapsed_time_when_available(self):
        advice = build_template_advice(
            {
                "display_name": "烟台红富士苹果 A 批次",
                "fruit_kind": "苹果",
                "variety": "红富士",
                "origin": "山东烟台",
                "storage_profile": {"room_temp_hours": 48, "ideal_temperature_c": "0-4"},
            },
            {
                "harvest_time": "2026-05-19 07:15:00",
                "package_time": "2026-05-19T10:45:00",
                "harvest_duration": "约 6 小时",
                "transport_duration": "约 2 小时 30 分钟",
            },
            {"city": "西安市", "temperature_c": 20.5, "humidity_percent": 72},
        )

        self.assertNotIn("采后时长", advice["consumer_tip"])
        self.assertNotIn("约 6 小时", advice["consumer_tip"])
        self.assertNotIn("运输时间约 2 小时 30 分钟", advice["consumer_tip"])

    def test_config_without_key_uses_template_fallback(self):
        generator = AdviceGenerator(AdviceConfig(enabled=True, api_key=""))

        advice = generator.generate({"fruit_kind": "苹果"}, {"id": "R1"}, {})

        self.assertEqual(advice["generated_by"], "template_fallback")
        self.assertEqual(advice["fallback_reason"], "disabled_or_missing_key")

    def test_deepseek_json_output_is_parsed(self):
        generator = AdviceGenerator(
            AdviceConfig(
                enabled=True,
                api_key="secret",
                base_url="https://api.deepseek.com",
                model="deepseek-v4-flash",
            ),
            transport=fake_transport_success,
        )

        advice = generator.generate({"fruit_kind": "苹果"}, {"id": "R1"}, {"temperature_c": 28})

        self.assertEqual(advice["generated_by"], "deepseek")
        self.assertEqual(advice["summary"], "建议当天食用")
        self.assertEqual(advice["storage_advice"], ["冷藏"])

    def test_deepseek_consumer_tip_is_not_backfilled_with_repeated_transport_facts(self):
        generator = AdviceGenerator(
            AdviceConfig(enabled=True, api_key="secret"),
            transport=fake_transport_success,
        )

        advice = generator.generate(
            {"fruit_kind": "橙子", "storage_profile": {"room_temp_hours": 24}},
            {"id": "R1", "transport_duration": "约 5 小时"},
            {"city": "西安市", "temperature_c": 25, "humidity_percent": 47},
        )

        self.assertEqual(advice["generated_by"], "deepseek")
        self.assertNotIn("约 5 小时", advice["consumer_tip"])
        self.assertNotIn("运输时长", advice["consumer_tip"])

    def test_deepseek_payload_requests_incremental_advice_without_fact_repetition(self):
        generator = AdviceGenerator(AdviceConfig(enabled=True, api_key="secret"))

        payload = generator._request_payload(
            {
                "fruit_kind": "苹果",
                "variety": "红富士",
                "origin": "山东烟台",
                "batch_id": "A20260517",
                "package_time": "2026-05-17 20:00:00",
            "storage_profile": {"ideal_temperature_c": "0-4"},
            },
            {
                "id": "R1",
                "harvest_time": "2026-05-18 08:00:00",
                "package_time": "2026-05-19T12:00:00",
                "complete_time": "2026-05-19T12:00:00",
                "harvest_duration": "约 28 小时",
                "transport_duration": "约 3 小时",
            },
            {"temperature_c": 29, "humidity_percent": 72, "weather_source": "open_meteo"},
        )
        prompt_text = json_text(payload)

        self.assertIn("增量建议", prompt_text)
        self.assertIn("结合采收时间、当前季节气候", prompt_text)
        self.assertIn("不以'当前产品为XX'开头", prompt_text)
        self.assertIn("2026-05-19T12:00:00", prompt_text)
        self.assertNotIn('"package_time": "2026-05-17 20:00:00"', prompt_text)
        self.assertIn("3-5", prompt_text)
        self.assertIn("scan_date", prompt_text)
        self.assertIn("season", prompt_text)

    def test_malformed_deepseek_output_uses_template_fallback(self):
        generator = AdviceGenerator(
            AdviceConfig(enabled=True, api_key="secret"),
            transport=fake_transport_malformed,
        )

        advice = generator.generate({"fruit_kind": "苹果"}, {"id": "R1"}, {})

        self.assertEqual(advice["generated_by"], "template_fallback")
        self.assertEqual(advice["fallback_reason"], "invalid_model_json")

    def test_deepseek_failure_falls_back_after_one_attempt_by_default(self):
        calls = []

        def failing_transport(url, payload, headers, timeout):
            calls.append(timeout)
            raise TimeoutError("deepseek timed out")

        generator = AdviceGenerator(
            AdviceConfig(enabled=True, api_key="secret", timeout=2.5),
            transport=failing_transport,
        )

        advice = generator.generate({"fruit_kind": "苹果"}, {"id": "R1"}, {})

        self.assertEqual(advice["generated_by"], "template_fallback")
        self.assertEqual(advice["fallback_reason"], "deepseek_request_failed")
        self.assertEqual(calls, [2.5])

    def test_readiness_reports_configuration_without_secret(self):
        generator = AdviceGenerator(
            AdviceConfig(
                enabled=True,
                api_key="secret",
                base_url="https://api.deepseek.com",
                model="deepseek-v4-flash",
                timeout=3.0,
            )
        )

        readiness = generator.readiness()

        self.assertTrue(readiness["enabled"])
        self.assertTrue(readiness["api_key_configured"])
        self.assertTrue(readiness["ready_for_live_check"])
        self.assertEqual(readiness["missing_env_vars"], [])
        self.assertEqual(readiness["model"], "deepseek-v4-flash")
        self.assertNotIn("api_key", readiness)
        self.assertNotIn("secret", str(readiness))

    def test_live_check_reports_missing_configuration_without_network(self):
        def fail_transport(url, payload, headers, timeout):
            raise AssertionError("transport should not run without an API key")

        generator = AdviceGenerator(
            AdviceConfig(enabled=True, api_key=""),
            transport=fail_transport,
        )

        result = generator.live_check()

        self.assertFalse(result["ok"])
        self.assertFalse(result["verified"])
        self.assertEqual(result["reason"], "missing_configuration")
        self.assertIn("DEEPSEEK_API_KEY", result["missing_env_vars"])

    def test_live_check_uses_deepseek_transport_when_configured(self):
        generator = AdviceGenerator(
            AdviceConfig(enabled=True, api_key="secret"),
            transport=fake_transport_success,
        )

        result = generator.live_check()

        self.assertTrue(result["ok"])
        self.assertTrue(result["verified"])
        self.assertEqual(result["generated_by"], "deepseek")
        self.assertEqual(result["summary"], "建议当天食用")


if __name__ == "__main__":
    unittest.main()
