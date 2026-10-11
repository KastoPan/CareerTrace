from app.copilot.providers.base import ModelRequest, ModelResponse


class MockCopilotProvider:
    provider_name = "mock"
    model_name = "career-copilot-mock-v1"

    def complete(self, request: ModelRequest) -> ModelResponse:
        task_name = request.task.get("intent", "unknown")
        return ModelResponse(
            content=[
                {
                    "type": "text",
                    "text": f"Mock Copilot 已完成 {task_name} 的状态流演练。",
                }
            ],
            usage={"input_tokens": 0, "output_tokens": 0},
            finish_reason="stop",
        )
