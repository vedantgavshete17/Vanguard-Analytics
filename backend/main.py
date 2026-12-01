from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware 
from backend.database import Base, engine
from backend import models

Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="Vanguard Analytics API",
    description="Backend for intelligent stock analytics",
    version="1.0.0"
)

# Allow frontend to communicate with backend
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5500",
        "http://127.0.0.1:5500"
    ],
    allow_methods=["*"],
    allow_headers=["*"]
)


# Homepage endpoint
@app.get("/")
def home():
    return {
        "message": "Welcome to Vanguard Analytics"
    }


# Health check endpoint
@app.get("/api/health")
def health_check():
    return {
        "status": "healthy",
        "service": "Vanguard Analytics Backend"
    }


# Sample stock data endpoint
@app.get("/api/stocks")
def get_stocks():
    return {
        "data_source": "mock",
        "currency": "INR",
        "stocks": [
            {
                "symbol": "RELIANCE.NS",
                "name": "Reliance Industries",
                "price": 1450.50,
                "change_percent": 1.25
            },
            {
                "symbol": "TCS.NS",
                "name": "Tata Consultancy Services",
                "price": 3850.75,
                "change_percent": -0.45
            },
            {
                "symbol": "INFY.NS",
                "name": "Infosys",
                "price": 1620.30,
                "change_percent": 0.85
            }
        ]
    }
