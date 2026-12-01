.PHONY: help install dev test lint run serve docker-build docker-up docker-cli clean

PYTHON ?= python
VENV   ?= .venv
BIN    := $(VENV)/Scripts/parser2gis-contacts.exe

help:  ## Показать список команд
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

install:  ## Установить зависимости
	$(PYTHON) -m pip install -r requirements.txt
	$(PYTHON) -m pip install -e .

dev:  ## Установить зависимости вместе с инструментами разработки
	$(PYTHON) -m pip install -r requirements.txt -r requirements-dev.txt
	$(PYTHON) -m pip install -e .

test:  ## Запустить тесты
	$(PYTHON) -m pytest -q

lint:  ## Проверить стиль кода
	$(PYTHON) -m flake8 parser2gis_contacts --max-line-length=110 --exclude=__pycache__

run:  ## Пример сбора данных (Москва, кофейни)
	$(BIN) parse --city "Москва" --query "кофейня" --rubric "Кофейни" --format all --max-records 50

serve:  ## Запустить веб-интерфейс локально
	$(BIN) serve --port 8000

urls:  ## Пример генерации ссылок
	$(BIN) gen-urls --cities "Москва,Казань" --query "кофейня" --rubrics "Кофейни,Кафе"

docker-build:  ## Собрать Docker-образ
	docker build -t parser2gis-contacts:latest .

docker-up:  ## Запустить веб-интерфейс в Docker
	docker compose up --build -d

docker-cli:  ## Запустить CLI в Docker
	docker compose run --rm cli parse --city "Москва" --query "кофейня" --format json

clean:  ## Удалить кэши и артефакты сборки
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	rm -rf .pytest_cache build dist *.egg-info .coverage htmlcov
