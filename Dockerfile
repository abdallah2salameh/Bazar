
# Use a lightweight Linux image with Python
FROM python:3.12-slim

# Set the working directory inside the container
WORKDIR /app

# Python environment settings
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Install Python dependencies
COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

# Copy the microservices into the image
COPY catalog/app.py catalog/app.py
COPY order/app.py order/app.py
COPY frontend/app.py frontend/app.py
