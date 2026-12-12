# The RcadeStation boot test runner (see runner.py): headless Chromium that
# boots one game per system each night. Optional: about 1 GB.
FROM python:3.12-slim
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
 && pip install --no-cache-dir playwright==1.65.3 \
 && playwright install --with-deps --only-shell chromium \
 && rm -rf /var/lib/apt/lists/* /root/.cache \
 && useradd -m -u 1000 runner
COPY runner.py /app/runner.py
USER runner
CMD ["python", "/app/runner.py"]
