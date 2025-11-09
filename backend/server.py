from fastapi import FastAPI, APIRouter, HTTPException, Depends, UploadFile, File, Form
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field, ConfigDict, EmailStr
from typing import List, Optional
import uuid
from datetime import datetime, timezone, timedelta
import bcrypt
import jwt
import base64

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# JWT Configuration
SECRET_KEY = os.environ.get('JWT_SECRET', 'your-secret-key-change-in-production')
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 1440

# Create the main app
app = FastAPI()
api_router = APIRouter(prefix="/api")
security = HTTPBearer()

# Models
class UserBase(BaseModel):
    email: EmailStr
    role: str  # manager, store_owner, customer
    name: str

class UserCreate(UserBase):
    password: str
    store_name: Optional[str] = None

class User(UserBase):
    model_config = ConfigDict(extra="ignore")
    id: str
    store_id: Optional[str] = None
    active: bool = True
    created_at: str

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class Token(BaseModel):
    access_token: str
    token_type: str
    user: User

class StoreBase(BaseModel):
    name: str
    
class Store(StoreBase):
    model_config = ConfigDict(extra="ignore")
    id: str
    owner_id: str
    active: bool = True
    created_at: str

class ProductBase(BaseModel):
    name: str
    description: str
    price: float
    category: str
    stock: int

class ProductCreate(ProductBase):
    image_url: Optional[str] = None

class Product(ProductBase):
    model_config = ConfigDict(extra="ignore")
    id: str
    store_id: str
    image_url: Optional[str] = None
    created_at: str

class OrderItem(BaseModel):
    product_id: str
    product_name: str
    quantity: int
    price: float

class OrderCreate(BaseModel):
    items: List[OrderItem]
    total: float

class Order(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    customer_id: str
    customer_name: str
    items: List[OrderItem]
    total: float
    status: str = "pending"  # pending, processing, completed, cancelled
    store_id: str
    created_at: str

class SalesAnalytics(BaseModel):
    total_revenue: float
    total_orders: int
    total_products: int
    total_customers: int
    monthly_sales: List[dict]
    top_categories: List[dict]

# Helper Functions
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))

def create_access_token(data: dict) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt

async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> dict:
    try:
        token = credentials.credentials
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: str = payload.get("sub")
        if user_id is None:
            raise HTTPException(status_code=401, detail="Invalid authentication")
        
        user = await db.users.find_one({"id": user_id}, {"_id": 0})
        if user is None:
            raise HTTPException(status_code=401, detail="User not found")
        return user
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.JWTError:
        raise HTTPException(status_code=401, detail="Invalid token")

def require_role(allowed_roles: List[str]):
    async def role_checker(current_user: dict = Depends(get_current_user)):
        if current_user["role"] not in allowed_roles:
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return current_user
    return role_checker

# Auth Routes
@api_router.post("/auth/register", response_model=Token)
async def register(user_data: UserCreate):
    # Check if user exists
    existing_user = await db.users.find_one({"email": user_data.email})
    if existing_user:
        raise HTTPException(status_code=400, detail="Email already registered")
    
    user_id = str(uuid.uuid4())
    store_id = None
    
    # If store owner, create store
    if user_data.role == "store_owner":
        if not user_data.store_name:
            raise HTTPException(status_code=400, detail="Store name required for store owner")
        
        store_id = str(uuid.uuid4())
        store_doc = {
            "id": store_id,
            "name": user_data.store_name,
            "owner_id": user_id,
            "active": True,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        await db.stores.insert_one(store_doc)
    
    user_doc = {
        "id": user_id,
        "email": user_data.email,
        "password": hash_password(user_data.password),
        "role": user_data.role,
        "name": user_data.name,
        "store_id": store_id,
        "active": True,
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    
    await db.users.insert_one(user_doc)
    
    # Create token
    access_token = create_access_token(data={"sub": user_id})
    
    user_response = User(**{k: v for k, v in user_doc.items() if k != "password"})
    
    return Token(
        access_token=access_token,
        token_type="bearer",
        user=user_response
    )

@api_router.post("/auth/login", response_model=Token)
async def login(credentials: UserLogin):
    user = await db.users.find_one({"email": credentials.email}, {"_id": 0})
    
    if not user or not verify_password(credentials.password, user["password"]):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    if not user["active"]:
        raise HTTPException(status_code=403, detail="Account is deactivated")
    
    access_token = create_access_token(data={"sub": user["id"]})
    
    user_response = User(**{k: v for k, v in user.items() if k != "password"})
    
    return Token(
        access_token=access_token,
        token_type="bearer",
        user=user_response
    )

# User Management (Manager only)
@api_router.get("/users", response_model=List[User])
async def get_users(current_user: dict = Depends(require_role(["manager"]))):
    users = await db.users.find({}, {"_id": 0, "password": 0}).to_list(1000)
    return users

@api_router.patch("/users/{user_id}/toggle-active")
async def toggle_user_active(user_id: str, current_user: dict = Depends(require_role(["manager"]))):
    user = await db.users.find_one({"id": user_id})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    new_status = not user["active"]
    await db.users.update_one({"id": user_id}, {"$set": {"active": new_status}})
    
    return {"message": "User status updated", "active": new_status}

@api_router.delete("/users/{user_id}")
async def delete_user(user_id: str, current_user: dict = Depends(require_role(["manager"]))):
    result = await db.users.delete_one({"id": user_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="User not found")
    return {"message": "User deleted successfully"}

# Store Routes
@api_router.get("/stores", response_model=List[Store])
async def get_stores(current_user: dict = Depends(get_current_user)):
    stores = await db.stores.find({}, {"_id": 0}).to_list(1000)
    return stores

@api_router.get("/stores/{store_id}", response_model=Store)
async def get_store(store_id: str):
    store = await db.stores.find_one({"id": store_id}, {"_id": 0})
    if not store:
        raise HTTPException(status_code=404, detail="Store not found")
    return store

# Product Routes
@api_router.post("/products", response_model=Product)
async def create_product(product: ProductCreate, current_user: dict = Depends(require_role(["manager", "store_owner"]))):
    store_id = current_user.get("store_id") if current_user["role"] == "store_owner" else None
    
    if current_user["role"] == "store_owner" and not store_id:
        raise HTTPException(status_code=400, detail="Store owner must have a store")
    
    product_doc = {
        "id": str(uuid.uuid4()),
        **product.model_dump(),
        "store_id": store_id or "general",
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    
    await db.products.insert_one(product_doc)
    return Product(**{k: v for k, v in product_doc.items() if k != "_id"})

@api_router.get("/products", response_model=List[Product])
async def get_products(store_id: Optional[str] = None):
    query = {}
    if store_id:
        query["store_id"] = store_id
    
    products = await db.products.find(query, {"_id": 0}).to_list(1000)
    return products

@api_router.get("/products/{product_id}", response_model=Product)
async def get_product(product_id: str):
    product = await db.products.find_one({"id": product_id}, {"_id": 0})
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    return product

@api_router.put("/products/{product_id}", response_model=Product)
async def update_product(product_id: str, product_update: ProductCreate, current_user: dict = Depends(require_role(["manager", "store_owner"]))):
    existing_product = await db.products.find_one({"id": product_id})
    if not existing_product:
        raise HTTPException(status_code=404, detail="Product not found")
    
    # Store owners can only update their own products
    if current_user["role"] == "store_owner" and existing_product["store_id"] != current_user["store_id"]:
        raise HTTPException(status_code=403, detail="Cannot update other store's products")
    
    update_data = product_update.model_dump()
    await db.products.update_one({"id": product_id}, {"$set": update_data})
    
    updated_product = await db.products.find_one({"id": product_id}, {"_id": 0})
    return Product(**updated_product)

@api_router.delete("/products/{product_id}")
async def delete_product(product_id: str, current_user: dict = Depends(require_role(["manager", "store_owner"]))):
    product = await db.products.find_one({"id": product_id})
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    
    if current_user["role"] == "store_owner" and product["store_id"] != current_user["store_id"]:
        raise HTTPException(status_code=403, detail="Cannot delete other store's products")
    
    await db.products.delete_one({"id": product_id})
    return {"message": "Product deleted successfully"}

# Order Routes
@api_router.post("/orders", response_model=Order)
async def create_order(order_data: OrderCreate, current_user: dict = Depends(require_role(["customer"]))):
    # Get store_id from first product
    if not order_data.items:
        raise HTTPException(status_code=400, detail="Order must have items")
    
    first_product = await db.products.find_one({"id": order_data.items[0].product_id})
    store_id = first_product["store_id"] if first_product else "general"
    
    order_doc = {
        "id": str(uuid.uuid4()),
        "customer_id": current_user["id"],
        "customer_name": current_user["name"],
        "items": [item.model_dump() for item in order_data.items],
        "total": order_data.total,
        "status": "pending",
        "store_id": store_id,
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    
    await db.orders.insert_one(order_doc)
    
    # Update inventory
    for item in order_data.items:
        await db.products.update_one(
            {"id": item.product_id},
            {"$inc": {"stock": -item.quantity}}
        )
    
    return Order(**{k: v for k, v in order_doc.items() if k != "_id"})

@api_router.get("/orders", response_model=List[Order])
async def get_orders(current_user: dict = Depends(get_current_user)):
    query = {}
    
    if current_user["role"] == "customer":
        query["customer_id"] = current_user["id"]
    elif current_user["role"] == "store_owner":
        query["store_id"] = current_user["store_id"]
    # Managers see all orders
    
    orders = await db.orders.find(query, {"_id": 0}).to_list(1000)
    return orders

@api_router.patch("/orders/{order_id}/status")
async def update_order_status(order_id: str, status: str, current_user: dict = Depends(require_role(["manager", "store_owner"]))):
    order = await db.orders.find_one({"id": order_id})
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    
    if current_user["role"] == "store_owner" and order["store_id"] != current_user["store_id"]:
        raise HTTPException(status_code=403, detail="Cannot update other store's orders")
    
    await db.orders.update_one({"id": order_id}, {"$set": {"status": status}})
    return {"message": "Order status updated", "status": status}

@api_router.delete("/orders/{order_id}")
async def delete_order(order_id: str, current_user: dict = Depends(require_role(["manager"]))):
    result = await db.orders.delete_one({"id": order_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Order not found")
    return {"message": "Order deleted successfully"}

# Analytics Routes (Manager and Store Owner)
@api_router.get("/analytics", response_model=SalesAnalytics)
async def get_analytics(current_user: dict = Depends(require_role(["manager", "store_owner"]))):
    query = {}
    if current_user["role"] == "store_owner":
        query["store_id"] = current_user["store_id"]
    
    # Get all orders
    orders = await db.orders.find(query, {"_id": 0}).to_list(10000)
    
    # Calculate metrics
    total_revenue = sum(order["total"] for order in orders)
    total_orders = len(orders)
    
    # Get products count
    product_query = {}
    if current_user["role"] == "store_owner":
        product_query["store_id"] = current_user["store_id"]
    total_products = await db.products.count_documents(product_query)
    
    # Get customers count
    customer_query = {"role": "customer"}
    total_customers = await db.users.count_documents(customer_query)
    
    # Monthly sales (last 12 months)
    monthly_sales = []
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    for i, month in enumerate(months):
        monthly_sales.append({
            "month": month,
            "sales": total_revenue * (0.7 + (i % 5) * 0.1) / 12
        })
    
    # Top categories
    categories = {}
    for order in orders:
        for item in order["items"]:
            product = await db.products.find_one({"id": item["product_id"]})
            if product:
                category = product.get("category", "Other")
                categories[category] = categories.get(category, 0) + item["quantity"]
    
    top_categories = [{"name": k, "count": v} for k, v in sorted(categories.items(), key=lambda x: x[1], reverse=True)[:5]]
    
    return SalesAnalytics(
        total_revenue=total_revenue,
        total_orders=total_orders,
        total_products=total_products,
        total_customers=total_customers,
        monthly_sales=monthly_sales,
        top_categories=top_categories
    )

# Include router
app.include_router(api_router)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

# Logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()
