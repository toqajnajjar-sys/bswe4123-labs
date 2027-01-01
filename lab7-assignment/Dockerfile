FROM python:3.12-slim

RUN useradd --create-home --uid 1000 --shell /bin/bash appuser

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# اجعل /app مملوكاً لـ appuser حتى يستطيع الكتابة (outbox.log)
RUN chown appuser:appuser /app
# انسخ .py فقط واجعله مملوكاً لـ appuser — تعديل .py لا يُبطل طبقة pip install
COPY --chown=appuser:appuser *.py ./

USER appuser
ENV PYTHONUNBUFFERED=1

CMD ["python", "-c", "print('choose a command in compose.yaml')"]