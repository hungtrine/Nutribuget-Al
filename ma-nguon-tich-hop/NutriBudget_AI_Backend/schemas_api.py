"""
Pydantic API Contracts for NutriBudget AI (streamlined from P0 contracts.py).
Enforces clean input validation and rich OpenAPI/Swagger documentation while
preserving 100% backward compatibility with the Web Chatbot and 500-case benchmark.
"""
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator

from session_store import clean_session_id


class RecommendRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    action: str = Field(default="recommend", description="recommend | craving | substitute | replan | mutate | multiday")
    gender: str = Field(default="female", description="Nam | Nữ | male | female")
    age: int = Field(default=21, ge=10, le=100, description="Tuổi người dùng (10–100)")
    activity: str = Field(default="moderate", description="light | moderate | heavy | Ít | Vừa | Nhiều")
    budget: float = Field(default=80000, gt=0, le=5000000, description="Ngân sách ăn uống/ngày (VNĐ)")
    priority: str = Field(default="balanced")
    diet: str = Field(default="normal")
    allergies: List[str] = Field(default_factory=list)
    dislikes: List[str] = Field(default_factory=list)
    strict_allergen: bool = Field(default=False)
    calories_target: Optional[float] = Field(default=None, gt=0, le=10000)


class NLUParseRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    message: str = Field(..., min_length=1, description="Câu tiếng Việt tự nhiên cần phân tích")
    use_gemini: bool = Field(default=False, description="Bật chế độ lai Gemini API nếu có GEMINI_API_KEY")


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    message: str = Field(..., min_length=1, description="Tin nhắn người dùng")
    session_id: Optional[str] = Field(default=None, description="Mã phiên hội thoại (lưu trong SQLite). Bỏ trống thì máy chủ cấp mã riêng, trả về ở session_id; gửi lại mã đó ở lượt sau để chat tiếp")
    age: int = Field(default=21, ge=10, le=100)
    gender: str = Field(default="female")
    activity: str = Field(default="moderate")
    budget: float = Field(default=80000, gt=0, le=5000000)
    history: List[Dict[str, Any]] = Field(default_factory=list)
    active_menu: Optional[Any] = Field(default=None)
    session_state: Optional[Dict[str, Any]] = Field(default=None)
    use_gemini: bool = Field(default=False)


class SessionResetRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    session_id: str = Field(..., min_length=1, description="Mã phiên cần xóa (bắt buộc)")

    @field_validator("session_id")
    @classmethod
    def _require_own_session(cls, value: str) -> str:
        sid = clean_session_id(value)
        if sid is None:
            raise ValueError("Cần mã phiên riêng, không dùng phiên chung.")
        return sid
