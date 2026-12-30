FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 HOME=/home/olist STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
WORKDIR /app
COPY docker/stage11/dashboard.lock /app/
RUN python -m pip install --no-cache-dir -r dashboard.lock && python -m pip check && mkdir -p /home/olist && chown 10001:10001 /home/olist
COPY dashboard/stage10/review.py dashboard/stage10/evidence_client.py /app/dashboard/stage10/
COPY dashboard/stage10/.streamlit/config.toml /app/dashboard/stage10/.streamlit/
COPY tests/check_stage10.py /app/tests/
COPY docker/stage11/configure_client.py /app/
RUN python configure_client.py
WORKDIR /app/dashboard/stage10
USER 10001:10001
EXPOSE 8510
CMD ["python", "-m", "streamlit", "run", "review.py", "--server.address", "0.0.0.0", "--server.port", "8510", "--server.headless", "true", "--browser.gatherUsageStats", "false"]
