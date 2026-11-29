"""HTTPX transport for the existing app Gemini adapter. No key/network needed."""
import json

import httpx


class EvaluatorModelTransport(httpx.BaseTransport):
    def __init__(self, request):
        self.request = request

    def handle_request(self, request):
        response = self.request({"kind": "model_request", "method": request.method,
            "url": str(request.url), "payload": json.loads(request.content)})
        return httpx.Response(response["status_code"], json=response["body"], request=request)
