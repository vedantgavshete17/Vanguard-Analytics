from sqlalchemy import Column, Integer, String, Float
from backend.database import Base


# Stock information table
class Stock(Base):

    __tablename__ = "stocks"

    id = Column(Integer, primary_key=True, index=True)

    symbol = Column(String, unique=True, nullable=False)

    name = Column(String, nullable=False)

    price = Column(Float, nullable=False)

    change_percent = Column(Float, default=0.0)


# Watchlist table
class Watchlist(Base):

    __tablename__ = "watchlist"

    id = Column(Integer, primary_key=True, index=True)

    symbol = Column(String, unique=True, nullable=False)


# Portfolio table
class Portfolio(Base):

    __tablename__ = "portfolio"

    id = Column(Integer, primary_key=True, index=True)

    symbol = Column(String, nullable=False)

    quantity = Column(Integer, nullable=False)

    buy_price = Column(Float, nullable=False)


# Price alerts table
class Alert(Base):

    __tablename__ = "alerts"

    id = Column(Integer, primary_key=True, index=True)

    symbol = Column(String, nullable=False)

    target_price = Column(Float, nullable=False)

    condition = Column(String, nullable=False)

    status = Column(String, default="active")
