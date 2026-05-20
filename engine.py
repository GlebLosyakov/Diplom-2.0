# engine.py
import hashlib
import random
from sqlalchemy.orm import Session
from sqlalchemy import func
from models import Event, Experiment 

def get_smart_variation(user_id: str, exp_name: str, db: Session):
    exp = db.query(Experiment).filter(Experiment.name == exp_name).first()
    if not exp:
        return "A"

    # Эпсилон-жадный выбор (Exploration)
    epsilon = 0.1 
    if random.random() < epsilon:
        return "A" if random.random() < 0.5 else "B"

    # Оптимизированный запрос: получаем все просмотры и клики одним запросом с группировкой
    stats_query = db.query(
        Event.variation,
        func.count(func.distinct(Event.id)).label('total_events'), # или разделение по event_type
    ).filter(Event.experiment_id == exp.id).group_by(Event.variation).all()
    
    # Чтобы сделать это максимально надежно и быстро, выберем агрегацию по типу события:
    counts = db.query(
        Event.variation,
        Event.event_type,
        func.count(Event.id)
    ).filter(Event.experiment_id == exp.id).group_by(Event.variation, Event.event_type).all()

    # Парсим структуру
    data = {"A": {"view": 0, "click": 0}, "B": {"view": 0, "click": 0}}
    for variation, event_type, count in counts:
        if variation in data and event_type in data[variation]:
            data[variation][event_type] = count

    # Считаем конверсию (Exploitation)
    views_a = data["A"]["view"]
    clicks_a = data["A"]["click"]
    cr_a = clicks_a / views_a if views_a > 0 else 0

    views_b = data["B"]["view"]
    clicks_b = data["B"]["click"]
    cr_b = clicks_b / views_b if views_b > 0 else 0

    return "B" if cr_b > cr_a else "A"

def get_variation(user_id: str, exp_name: str):
    # Детерминированное хеширование для классического распределения (без бандитов)
    hash_value = hashlib.md5(f"{user_id}:{exp_name}".encode('utf-8')).hexdigest()
    return "B" if int(hash_value, 16) % 100 < 50 else "A"