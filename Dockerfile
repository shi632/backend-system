FROM python:3.12

# Ensure Python writes logs straight to stdout/stderr (no block buffering)
# so `docker logs` shows messages immediately.
ENV PYTHONUNBUFFERED=1
ENV PYTHONIOENCODING=UTF-8

# Set the working directory in the container
WORKDIR /app

# Copy requirements first for better caching
# COPY requirements.txt .

# Copy the FastAPI application code
COPY . .

# Copy the requirements file and install dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Expose port 8000 to the outside world
EXPOSE 8000

# Command to run the application
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4"]
