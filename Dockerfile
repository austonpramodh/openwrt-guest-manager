# --- Base ---
FROM python:3.11-slim

# Prevent python writing .pyc and ensure stdout flush
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# System deps for paramiko (libffi, openssh client optional)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libffi-dev openssh-client \
    && rm -rf /var/lib/apt/lists/*

# App
WORKDIR /app
COPY requirements.txt /app/
RUN pip install --no-cache-dir -r requirements.txt

# Copy code
COPY app.py /app/app.py
# COPY devices.yaml /app/devices.yaml

# Create a mount point for SSH keys
RUN mkdir -p /keys && chmod 700 /keys

# Streamlit defaults
ENV STREAMLIT_SERVER_PORT=8501 \
    STREAMLIT_SERVER_HEADLESS=true

EXPOSE 8501
CMD ["streamlit", "run", "app.py", "--server.enableXsrfProtection=false", "--server.port=8501", "--server.address=0.0.0.0"]
