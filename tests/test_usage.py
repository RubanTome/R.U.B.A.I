from types import SimpleNamespace

from rubai.usage import Usage, UsageMeter


def test_from_api_dict_object_and_none():
    d = {"input_tokens": 1, "cache_read_input_tokens": 2, "output_tokens": "3"}
    assert Usage.from_api(d) == Usage(input=1, cache_read=2, output=3)
    obj = SimpleNamespace(input_tokens=5, output_tokens=6, cache_read_input_tokens=None)
    assert Usage.from_api(obj) == Usage(input=5, output=6)
    assert Usage.from_api(None).total == 0


def test_meter_adds_up_tool_rounds():
    m = UsageMeter()
    m.feed({"type": "message_start", "message": {"usage": {"input_tokens": 10}}})
    m.feed({"type": "message_delta", "usage": {"output_tokens": 5}})
    m.feed({"type": "message_stop"})
    assert m.usage == Usage(input=10, output=5)
    m.feed({"type": "message_start", "message": {"usage": {"input_tokens": 20}}})
    assert m.feed({"type": "message_delta", "usage": {"output_tokens": 7}})
    assert not m.feed({"type": "message_delta", "usage": {"output_tokens": 7}})
    assert not m.feed({"type": "content_block_delta"})
    assert m.usage.to_dict() == {
        "input": 30,
        "cache_read": 0,
        "cache_write": 0,
        "output": 12,
        "total": 42,
    }
