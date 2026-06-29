from typing import Any, Optional, Union

from pydantic import BaseModel


class SuccessResponse(BaseModel):
    code: int
    message: str
    data: Optional[Any] = None
    success: bool = True


class ErrorResponse(BaseModel):
    code: int
    message: str
    data: Optional[Any] = None
    success: bool = False


class AddedByResponse(BaseModel):
    id: int
    name: str


ResponseModel = Union[SuccessResponse, ErrorResponse]
