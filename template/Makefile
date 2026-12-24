# Будет расти по ходу курса. Правило: команду, которую приходится
# вспоминать по истории терминала, оформляем целью здесь.
.PHONY: help install check data prepare train eval test lint pipeline leaderboard serve docker-build docker-run up up-lite down logs ps drift

PY := python

help:            ## Показать список команд
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS=":.*?## "}; {printf "  \033[36m%-10s\033[0m %s\n", $$1, $$2}'

install:         ## Установить зависимости
	$(PY) -m pip install -U pip
	$(PY) -m pip install -r requirements.txt -r requirements-dev.txt

check:           ## Проверить окружение
	$(PY) -m src.smoke_check

data:            ## Сгенерировать сырой датасет
	$(PY) -m src.data.generate

prepare:         ## Подготовить train/val/test
	$(PY) -m src.data.prepare

train:           ## Обучить модель
	$(PY) -m src.train

eval:            ## Проверить модель на тесте и применить порог качества
	$(PY) -m src.evaluate

pipeline:        ## Воспроизвести DVC pipeline
	dvc repro

leaderboard:     ## Собрать таблицу лидеров из MLflow
	$(PY) scripts/leaderboard.py

test:            ## Прогнать тесты
	$(PY) -m pytest

lint:            ## Проверить стиль
	ruff check src tests

serve:           ## Запустить REST API локально
	$(PY) -m uvicorn src.service.app:app --host 127.0.0.1 --port 8000 --reload --no-access-log

docker-build:    ## Собрать Docker-образ
	docker build -f docker/Dockerfile -t churn-service:local .

docker-run:      ## Запустить Docker-контейнер
	docker run --rm -p 127.0.0.1:8000:8000 --mount "type=bind,source=$(CURDIR)/models,target=/app/models,readonly" churn-service:local

COMPOSE := docker compose --env-file docker/.env -f docker/docker-compose.yml

up:              ## Поднять полный MLOps-стенд
	$(COMPOSE) --profile full up -d --build

up-lite:         ## Поднять облегчённый MLOps-стенд
	$(COMPOSE) --profile lite up -d --build

down:            ## Остановить стенд без удаления данных
	$(COMPOSE) --profile "*" down

logs:            ## Посмотреть журналы стенда
	$(COMPOSE) logs --tail 100

ps:              ## Посмотреть состояние контейнеров
	$(COMPOSE) --profile "*" ps -a

drift: ## Отчёт о дрейфе данных
	$(PY) -m src.data.generate --drift --out data/raw/fresh.csv --n 5000
	$(PY) -m src.monitoring.drift --current data/raw/fresh.csv
