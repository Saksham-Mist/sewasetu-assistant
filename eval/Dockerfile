FROM python:3.11-slim
WORKDIR /eval
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# the eval code is mounted at /eval at run time, so changes need no rebuild
CMD ["python", "run_personas.py", "--help"]
