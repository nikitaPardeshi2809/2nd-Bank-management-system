from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from database import get_connection, create_tables
from schemas import CustomerCreate, AccountCreate, TransactionAmount, TransferRequest

@asynccontextmanager
async def lifespan(app: FastAPI):
    create_tables()
    yield

app = FastAPI(title="Banking Management System API", lifespan=lifespan)

# 1. Register Customer
@app.post("/customers", status_code=201)
def register_customer(customer: CustomerCreate):
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            INSERT INTO customer (full_name, email, phone, address)
            VALUES (%s, %s, %s, %s)
            RETURNING customer_id
        """, (customer.full_name, customer.email, customer.phone, customer.address))
        customer_id = cur.fetchone()[0]
        conn.commit()
        return {"message": "Customer registered successfully", "customer_id": customer_id}
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        cur.close()
        conn.close()

# 2. Create Bank Account
@app.post("/accounts", status_code=201)
def create_account(account: AccountCreate):
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            INSERT INTO account (customer_id, account_type)
            VALUES (%s, %s)
            RETURNING account_number
        """, (account.customer_id, account.account_type))
        account_number = cur.fetchone()[0]
        conn.commit()
        return {"message": "Bank account created", "account_number": account_number}
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        cur.close()
        conn.close()

# 3. Deposit Money
@app.post("/accounts/deposit")
def deposit_money(tx: TransactionAmount):
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT account_id FROM account
            WHERE account_number = %s AND status = 'Active'
            FOR UPDATE
        """, (tx.account_number,))
        result = cur.fetchone()
        if not result:
            raise HTTPException(status_code=404, detail="Account not found or inactive")

        account_id = result[0]
        cur.execute("UPDATE account SET balance = balance + %s WHERE account_id = %s", (tx.amount, account_id))
        cur.execute("""
            INSERT INTO transactions (account_id, transaction_type, amount, description)
            VALUES (%s, 'Deposit', %s, 'Money deposited')
        """, (account_id, tx.amount))
        conn.commit()
        return {"message": "Money deposited successfully", "amount": tx.amount}
    except HTTPException:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        cur.close()
        conn.close()

# 4. Withdraw Money
@app.post("/accounts/withdraw")
def withdraw_money(tx: TransactionAmount):
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT account_id, balance FROM account
            WHERE account_number = %s AND status = 'Active'
            FOR UPDATE
        """, (tx.account_number,))
        result = cur.fetchone()
        if not result:
            raise HTTPException(status_code=404, detail="Account not found or inactive")

        account_id, balance = result
        if balance < tx.amount:
            raise HTTPException(status_code=400, detail="Insufficient balance")

        cur.execute("UPDATE account SET balance = balance - %s WHERE account_id = %s", (tx.amount, account_id))
        cur.execute("""
            INSERT INTO transactions (account_id, transaction_type, amount, description)
            VALUES (%s, 'Withdrawal', %s, 'Money withdrawn')
        """, (account_id, tx.amount))
        conn.commit()
        return {"message": "Withdrawal successful", "amount": tx.amount}
    except HTTPException:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        cur.close()
        conn.close()

# 5. Fund Transfer
@app.post("/accounts/transfer")
def transfer_money(req: TransferRequest):
    if req.sender_account == req.receiver_account:
        raise HTTPException(status_code=400, detail="Sender and receiver accounts cannot be the same")

    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT account_id, account_number, balance, status
            FROM account
            WHERE account_number IN (%s, %s)
            ORDER BY account_number
            FOR UPDATE
        """, (req.sender_account, req.receiver_account))
        accounts = {row[1]: row for row in cur.fetchall()}

        if req.sender_account not in accounts or req.receiver_account not in accounts:
            raise HTTPException(status_code=404, detail="Sender or receiver account not found")

        sender_data = accounts[req.sender_account]
        receiver_data = accounts[req.receiver_account]

        if sender_data[3] != "Active" or receiver_data[3] != "Active":
            raise HTTPException(status_code=400, detail="Both accounts must be active")
        if sender_data[2] < req.amount:
            raise HTTPException(status_code=400, detail="Insufficient balance")

        cur.execute("UPDATE account SET balance = balance - %s WHERE account_id = %s", (req.amount, sender_data[0]))
        cur.execute("UPDATE account SET balance = balance + %s WHERE account_id = %s", (req.amount, receiver_data[0]))

        cur.execute("""
            INSERT INTO transactions (account_id, transaction_type, amount, related_account_number, description)
            VALUES (%s, 'Transfer Out', %s, %s, 'Money transferred')
        """, (sender_data[0], req.amount, req.receiver_account))
        cur.execute("""
            INSERT INTO transactions (account_id, transaction_type, amount, related_account_number, description)
            VALUES (%s, 'Transfer In', %s, %s, 'Money received')
        """, (receiver_data[0], req.amount, req.sender_account))

        conn.commit()
        return {"message": "Fund transfer successful"}
    except HTTPException:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        cur.close()
        conn.close()

# 6. Check Account Balance
@app.get("/accounts/{account_number}")
def check_balance(account_number: int):
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT c.full_name, a.account_number, a.account_type, a.balance, a.status
            FROM account a
            JOIN customer c ON a.customer_id = c.customer_id
            WHERE a.account_number = %s
        """, (account_number,))
        result = cur.fetchone()
        if not result:
            raise HTTPException(status_code=404, detail="Account not found")
        return {
            "customer_name": result[0],
            "account_number": result[1],
            "account_type": result[2],
            "balance": result[3],
            "status": result[4]
        }
    finally:
        cur.close()
        conn.close()

# 7 & 8. Transaction History & Mini Statement
@app.get("/accounts/{account_number}/transactions")
def get_transactions(account_number: int, limit: int | None = None):
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT t.transaction_id, t.transaction_type, t.amount,
                   t.related_account_number, t.description, t.created_at
            FROM transactions t
            JOIN account a ON t.account_id = a.account_id
            WHERE a.account_number = %s
            ORDER BY t.created_at DESC, t.transaction_id DESC
            LIMIT %s
        """, (account_number, limit))
        rows = cur.fetchall()
        return [
            {
                "transaction_id": r[0],
                "type": r[1],
                "amount": r[2],
                "related_account": r[3],
                "description": r[4],
                "created_at": r[5]
            }
            for r in rows
        ]
    finally:
        cur.close()
        conn.close()
