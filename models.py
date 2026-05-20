from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Float, Boolean, Text
from sqlalchemy.orm import relationship
from sqlalchemy.ext.declarative import declarative_base
from datetime import datetime

Base = declarative_base()

class Site(Base):
    __tablename__ = "sites"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, unique=True)  # Название (напр. "Мой Магазин")
    domain = Column(String)            # URL (напр. "https://myshop.com")
    api_key = Column(String, unique=True) # Ключ для клиентского JS
    
    experiments = relationship("Experiment", back_populates="site")

class Experiment(Base):
    __tablename__ = "experiments"
    id = Column(Integer, primary_key=True, index=True)
    site_id = Column(Integer, ForeignKey("sites.id"))
    name = Column(String, unique=True)
    
    # Новые параметры для "универсальности" и "аналогов"
    status = Column(String, default="draft") # draft, active, paused, finished
    traffic_split = Column(Float, default=1.0) # Какой % трафика пускаем в тест (0.0 - 1.0)
    algorithm = Column(String, default="epsilon_greedy") # bandit, classic, thompson
    
    # Математические параметры
    epsilon = Column(Float, default=0.1)
    min_sample_size = Column(Integer, default=100) # Сколько данных нужно собрать перед включением бандита
    
    created_at = Column(DateTime, default=datetime.utcnow)

    site = relationship("Site", back_populates="experiments")
    ui_changes = relationship("UIChange", back_populates="experiment")
    events = relationship("Event", back_populates="experiment")
    expected_cr = Column(Float, default=10.0)  # Ожидаемая базовая конверсия в %

class UIChange(Base):
    __tablename__ = "ui_changes"
    id = Column(Integer, primary_key=True, index=True)
    experiment_id = Column(Integer, ForeignKey("experiments.id"))
    
    # Теперь храним более подробную информацию для выбора из списка
    selector = Column(String)        # CSS селектор
    element_type = Column(String)    # button, a, div (для фильтрации в меню)
    element_text = Column(String)    # Текст на элементе (чтобы админ понимал, что это)
    
    change_type = Column(String)     # style, text, html
    value_a = Column(Text)           # Оригинал
    value_b = Column(Text)           # Вариант

    experiment = relationship("Experiment", back_populates="ui_changes")

class Event(Base):
    __tablename__ = "events"
    id = Column(Integer, primary_key=True, index=True)
    experiment_id = Column(Integer, ForeignKey("experiments.id"))
    user_id = Column(String)
    variation = Column(String)
    event_type = Column(String)
    timestamp = Column(DateTime, default=datetime.utcnow)

    experiment = relationship("Experiment", back_populates="events")

class Stats(Base):
    __tablename__ = "stats"
    id = Column(Integer, primary_key=True, index=True)
    experiment_name = Column(String)
    variation = Column(String)
    views = Column(Integer, default=0)
    clicks = Column(Integer, default=0)