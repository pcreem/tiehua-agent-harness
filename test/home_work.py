from pydantic import BaseModel
from typing import Optional, Generic, TypeVar, Any

T = TypeVar("T", bound=BaseModel)

class ToolError(BaseModel):
    type: str
    message: str
    retryable: bool = True

class ToolResult(BaseModel, Generic[T]):
    success: bool
    data: Optional[T] = None
    error: Optional[ToolError] = None

    @classmethod
    def ok(cls, data: T) -> "ToolResult[T]":
        return cls(success=True, data=data)

    @classmethod
    def fail(cls, error_type: str, message: str, retryable: bool = True) -> "ToolResult":
        return cls(
            success=False,
            error=ToolError(type=error_type, message=message, retryable=retryable)
        )

# 測試：成功路徑
# 測試：成功路徑
class WeatherData(BaseModel):
    city: str
    temperature: float

result = ToolResult.ok(WeatherData(city="Taipei", temperature=25.0))

assert result.success is True
assert result.data.temperature == 25.0



# 測試：失敗路徑
err = ToolResult.fail("api_error", "Open-Meteo API timeout", retryable=True)

assert err.success is False
assert err.error.retryable is True

print(result.model_dump_json(indent=2))
print(err.model_dump_json(indent=2))