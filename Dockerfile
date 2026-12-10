# Use an official Python runtime as a parent image
FROM python:3.12-slim

# Set the working directory in the container
WORKDIR /app

# Flush stdout/stderr immediately for real-time cloud logs
ENV PYTHONUNBUFFERED=1

# Copy the requirements file into the container
COPY requirements.txt .

# Install any needed packages specified in requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Copy the current directory contents into the container at /app
COPY . .

# Ensure the assets and data directories exist
RUN mkdir -p data/downloads

# Expose the port for Railway/Render health checks
EXPOSE 8080

# Run main.py when the container launches
CMD ["python", "main.py"]
