FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY config/requirements-stage9.txt /app/config/
RUN python -m pip install --no-cache-dir -r config/requirements-stage9.txt && python -m pip check
COPY src/api/olist_app.py src/api/olist_evidence.py src/api/olist_console.html /app/src/api/
COPY reports/stage5g_holdout.txt reports/stage6c_promise_study.txt reports/stage6d_june_replay.txt reports/stage8b_monitoring.json /app/reports/
COPY tests/test_stage9_api.py /app/tests/
RUN touch src/__init__.py src/api/__init__.py
USER 10001:10001
EXPOSE 8059
CMD ["python", "-m", "uvicorn", "src.api.olist_app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8059"]
