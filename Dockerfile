FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
COPY frontend ./frontend
COPY run.py .

ENV HOST=0.0.0.0
ENV PORT=8000
ENV OPEN_BROWSER=0
ENV COMMUNITY_DATA_DIR=/app/data

EXPOSE 8000
CMD ["python", "run.py"]
