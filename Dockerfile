FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
# Latih model saat build (dari data sintetis) bila model.joblib tidak ikut disalin.
# Untuk model dari data berlabel asli: latih dengan train.py, lalu salin model.joblib ke sini.
RUN python -c "from pathlib import Path; from buzzer_detector.modeling import load_bundle; load_bundle(Path('model.joblib'))"

EXPOSE 8000
CMD ["sh", "-c", "uvicorn web.app:app --host 0.0.0.0 --port ${PORT}"]
