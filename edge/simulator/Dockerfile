# Same OS/arch as a Raspberry Pi 4/5 on 64-bit Raspberry Pi OS (Debian 12 Bookworm, aarch64).
# Native on Apple Silicon; emulated via QEMU on x86 hosts. drink_v2.eim is an aarch64 binary,
# so the camera model runs here exactly as on the Pi.
FROM arm64v8/python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# edge_impulse_linux imports pyaudio even for image models; pyaudio builds against PortAudio.
RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libc6-dev portaudio19-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pi_gateway/requirements.txt pi_gateway/requirements-vision.txt pi_gateway/
RUN pip install -r pi_gateway/requirements-vision.txt pyaudio

# The gateway is copied unmodified; the simulator only points SERIAL_PORT at its fake ESP32
# and CAMERA_SOURCE at the browser webcam relay. Models are mounted at pi_gateway/models.
COPY pi_gateway/gateway pi_gateway/gateway
COPY pi_gateway/products.drink_v2.json pi_gateway/
COPY simulator simulator

EXPOSE 8080
CMD ["python", "simulator/server.py"]
