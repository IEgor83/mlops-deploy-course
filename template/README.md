# MLOps churn project

Учебный проект курса MLOps: воспроизводимый пайплайн классификации оттока клиентов. Данные синтетические и генерируются локально.

## Запуск

Требуется Python 3.11 и GNU Make. Из корня проекта:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-dev.txt
make data
make prepare
make train
```

Обученная модель с препроцессором сохраняется в `models/model.joblib`, метрики validation — в `reports/train_metrics.json`. Для выбора `logreg`, `random_forest` или `gradient_boosting` измените `train.model` в `params.yaml`. Параметры алгоритмов также задаются там. Сравнение экспериментов: [reports/EXPERIMENTS.md](reports/EXPERIMENTS.md).

## Структура и статус

- `src/data/generate.py` генерирует данные.
- `src/data/prepare.py` очищает данные и создаёт стратифицированные train/val/test выборки.
- `src/features.py` строит препроцессор признаков.
- `src/train.py` обучает выбранную модель и сохраняет метрики.
- `params.yaml` хранит seed, пути, признаки и гиперпараметры.

Уже реализованы подготовка данных, обучение трёх моделей и сравнение экспериментов. Сервис, CI/CD и мониторинг добавляются в следующих уроках.

## Данные и DVC

Сырой датасет и обученная модель версионируются DVC. В Git коммитятся указатели `data/raw/churn.csv.dvc` и `models/model.joblib.dvc`; сами `churn.csv` и `model.joblib` хранятся в DVC remote. Описание колонок и дефектов находится в [data/README.md](data/README.md).

После клонирования установите зависимости, настройте remote по инструкции к занятию 4 и выполните `dvc pull`. Чтобы обновить данные, запустите `make data`, затем выполните `dvc add data/raw/churn.csv` и `dvc push`.

Указатель `.dvc` нужен в Git: он связывает коммит кода с конкретным хешем данных. Если коммитить CSV вместо указателя, история Git разрастётся при каждой версии; если не коммитить указатель, участники не смогут определить, какую версию данных скачать.
