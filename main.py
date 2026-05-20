# python -m uvicorn main:app --reload

import csv
import math
import os
import random
import re
from io import StringIO
from typing import List

from fastapi import FastAPI, Depends, Request, Response, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.exc import IntegrityError
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
import httpx
from bs4 import BeautifulSoup

# Импорты твоих модулей
from analytics import calculate_ab_results
import models
from models import Event, Experiment, UIChange, Site
from engine import get_smart_variation, get_variation



# --- ИНИЦИАЛИЗАЦИЯ API ---
app = FastAPI(title="A/B Testing Platform API")

# --- НАСТРОЙКИ БАЗЫ ДАННЫХ ---
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./ab_test.db")

if DATABASE_URL.startswith("postgres://"):
    # Корректировка для совместимости с SQLAlchemy в некоторых сервисах деплоя (Heroku/Render)
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

if "sqlite" in DATABASE_URL:
    engine = create_engine(
        DATABASE_URL, 
        connect_args={"check_same_thread": False, "timeout": 30}
    )
else:
    # Для PostgreSQL настройки пула соединений (важно для параллельных юзеров!)
    engine = create_engine(
        DATABASE_URL,
        pool_size=20,          # Максимум 20 удерживаемых соединений
        max_overflow=10,       # Возможность временно открыть еще 10 поверх пула
        pool_timeout=30,
        pool_recycle=1800
    )
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Создание таблиц при запуске
models.Base.metadata.create_all(bind=engine)

# --- МИДЛВЕР И СТАТИКА ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory="static"), name="static")

# --- МОДЕЛИ ДАННЫХ (Pydantic) ---

# Вспомогательная модель для массива изменений
class UIChangeItem(BaseModel):
    selector: str
    element_type: str
    element_text: str
    change_type: str
    value_a: str
    value_b: str

# Исправленная модель создания эксперимента (Ожидает массив changes)
class ExperimentCreate(BaseModel):
    name: str
    algorithm: str = "epsilon_greedy"
    expected_cr: float = 10.0
    status: str = "draft"
    changes: List[UIChangeItem]

class ExperimentOut(BaseModel):
    id: int
    site_id: int
    name: str
    algorithm: str
    expected_cr: float
    status: str
    traffic_split: float
    epsilon: float
    min_sample_size: int

    class Config:
        from_attributes = True

class LogEventRequest(BaseModel):
    user_id: str
    experiment_name: str
    variation: str
    event_type: str

# --- ЗАВИСИМОСТИ ---
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# --- ЭНДПОИНТЫ СОБЫТИЙ И КОНФИГОВ ---

@app.post("/log_event")
def log_event(request: LogEventRequest, db: Session = Depends(get_db)):
    exp = db.query(Experiment).filter(Experiment.name == request.experiment_name).first()
    if not exp:
        raise HTTPException(status_code=404, detail="Эксперимент не найден")

    new_event = Event(
        user_id=request.user_id,
        experiment_id=exp.id,
        variation=request.variation,
        event_type=request.event_type
    )
    db.add(new_event)
    db.commit()
    return {"status": "success", "event_id": new_event.id}

@app.get("/client_config")
def get_config(url: str, user_id: str, db: Session = Depends(get_db)):
    # Отдаем только активные тесты
    experiments = db.query(Experiment).filter(Experiment.status.in_(["active", "in_progress"])).all()
    active_exps = []
    
    for exp in experiments:
        variant = get_smart_variation(user_id, exp.name, db)
        changes = db.query(UIChange).filter(UIChange.experiment_id == exp.id).all()
        
        # Строгая синхронизация ключей с test_client.html
        active_exps.append({
            "id": exp.id,
            "name": exp.name,
            "variant": variant,
            "changes": [
                {
                    "selector": c.selector,
                    "change_type": c.change_type,
                    "value_b": c.value_b 
                } for c in changes
            ]
        })
        
    return {"active_experiments": active_exps}

# --- ЭНДПОИНТЫ ЭКСПЕРИМЕНТОВ ---

@app.post("/experiments", response_model=ExperimentOut)
def create_experiment(data: ExperimentCreate, db: Session = Depends(get_db)):
    # Базовый сайт-заглушка для системы (если мультидоменность пока не нужна)
    site = db.query(Site).first()
    if not site:
        site = Site(name="Default Site", domain="localhost", api_key="12345")
        db.add(site)
        db.commit()

    # Проверяем уникальность имени
    if db.query(Experiment).filter(Experiment.name == data.name).first():
        raise HTTPException(status_code=409, detail="Эксперимент с таким названием уже существует")

    # 1. Создаем эксперимент
    new_exp = Experiment(
        site_id=site.id,
        name=data.name,
        algorithm=data.algorithm,
        expected_cr=data.expected_cr,
        status=data.status
    )
    db.add(new_exp)
    db.commit()
    db.refresh(new_exp)

    # 2. Перебираем массив changes и сохраняем изменения
    for change in data.changes:
        ui_change = UIChange(
            experiment_id=new_exp.id,
            selector=change.selector,
            change_type=change.change_type,
            value_a=change.value_a,
            value_b=change.value_b,
            element_type=change.element_type,
            element_text=change.element_text
        )
        db.add(ui_change)

    db.commit()
    return new_exp

@app.get("/experiments")
def list_experiments(db: Session = Depends(get_db)):
    return db.query(Experiment).order_by(Experiment.id.desc()).all()

@app.delete("/experiments/{exp_id}")
def delete_experiment(exp_id: int, db: Session = Depends(get_db)):
    exp = db.query(Experiment).filter(Experiment.id == exp_id).first()
    if exp:
        # При удалении эксперимента SQLAlchemy сама может удалить связанные UIChange и Events,
        # если настроено каскадное удаление. Для надежности удаляем вручную.
        db.query(UIChange).filter(UIChange.experiment_id == exp_id).delete()
        db.query(Event).filter(Event.experiment_id == exp_id).delete()
        db.delete(exp)
        db.commit()
    return {"status": "deleted"}

# НОВЫЙ ЭНДПОИНТ: Изменение статуса (для кнопки "Завершить тест")
@app.put("/experiments/{exp_id}/status")
def update_experiment_status(exp_id: int, status: str, db: Session = Depends(get_db)):
    exp = db.query(Experiment).filter(Experiment.id == exp_id).first()
    if not exp:
        raise HTTPException(status_code=404, detail="Эксперимент не найден")
    
    exp.status = status
    db.commit()
    return {"status": "success", "new_status": status}

# --- ЭНДПОИНТ АНАЛИТИКИ И ЭКСПОРТА ---

# ЕДИНЫЙ эндпоинт аналитики (заменяет старые /stats и /analytics)
@app.get("/analytics")
def get_detailed_analytics(experiment_name: str, db: Session = Depends(get_db)):
    exp = db.query(Experiment).filter(Experiment.name == experiment_name).first()
    if not exp:
        raise HTTPException(status_code=404, detail="Эксперимент не найден")

    # Считаем сырые данные динамически из таблицы Event
    def count_events(variation, event_type):
        return db.query(Event).filter(
            Event.experiment_id == exp.id,
            Event.variation == variation,
            Event.event_type == event_type
        ).count()

    views_a = count_events("A", "view")
    clicks_a = count_events("A", "click")
    views_b = count_events("B", "view")
    clicks_b = count_events("B", "click")

    # Вызываем математику
    results = calculate_ab_results(views_a, clicks_a, views_b, clicks_b)

    return {
        "experiment_name": exp.name,
        "status": exp.status,
        "expected_cr": exp.expected_cr,
        "variants": {
            "A": {"views": views_a, "clicks": clicks_a, "cr": results.get("cr_a", 0)},
            "B": {"views": views_b, "clicks": clicks_b, "cr": results.get("cr_b", 0)}
        },
        "statistics": {
            "p_value": results.get("p_value", 1.0),
            "significant": results.get("is_significant", False),
            "lift": results.get("lift", 0)
        }
    }

# НОВЫЙ ЭНДПОИНТ: Экспорт CSV
@app.get("/export_csv")
def export_csv(experiment_name: str, db: Session = Depends(get_db)):
    exp = db.query(Experiment).filter(Experiment.name == experiment_name).first()
    if not exp:
        raise HTTPException(status_code=404, detail="Эксперимент не найден")
    
    events = db.query(Event).filter(Event.experiment_id == exp.id).all()
    
    # Формируем CSV в памяти
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(['ID', 'User ID', 'Variation', 'Event Type', 'Timestamp'])
    
    for event in events:
        writer.writerow([event.id, event.user_id, event.variation, event.event_type, event.timestamp])
        
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]), 
        media_type="text/csv", 
        headers={"Content-Disposition": f"attachment; filename=export_{experiment_name}.csv"}
    )

# --- УТИЛИТЫ ПАРСИНГА САЙТОВ ---

@app.get("/parse_elements")
async def parse_elements(url: str):
    try:
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        async with httpx.AsyncClient() as client:
            response = await client.get(url, headers=headers, timeout=5.0)
            
        if response.status_code != 200:
            raise HTTPException(status_code=400, detail="Не удалось скачать указанную страницу")

        soup = BeautifulSoup(response.text, 'html.parser')
        elements = []
        
        for tag in soup.find_all(['button', 'a', 'h1', 'h2', 'span', 'div']):
            text = tag.get_text(strip=True)
            if not text or len(text) > 100: 
                continue
            
            if tag.get('id'):
                selector = f"#{tag.get('id')}"
            elif tag.get('class'):
                selector = f"{tag.name}.{'.'.join(tag.get('class'))}"
            else:
                selector = tag.name

            elements.append({"text": text, "selector": selector, "type": tag.name})
            
        return {"url": url, "elements": elements[:50]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get('/favicon.ico', include_in_schema=False)
async def favicon():
    return Response(status_code=204)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)