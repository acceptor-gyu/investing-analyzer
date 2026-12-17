import json
import urllib.request


class EngineError(Exception):
    """모델을 호출할 수 없거나 응답을 쓸 수 없는 경우."""


def post_json(url, payload, timeout, headers=None):
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)
