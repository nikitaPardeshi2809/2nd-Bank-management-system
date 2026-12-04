from pydantic import BaseModel, EmailStr, Field
from decimal import Decimal
from typing import Literal


class CustomerCreate(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    phone: str = Field(..., min_length=5, max_length=20)
    address: str | None = None


class AccountCreate(BaseModel):
    customer_id: int
    account_type: Literal["Savings", "Current"]


class TransactionAmount(BaseModel):
    account_number: int
    amount: Decimal = Field(..., gt=0, decimal_places=2)


class TransferRequest(BaseModel):
    sender_account: int
    receiver_account: int
    amount: Decimal = Field(..., gt=0, decimal_places=2)
