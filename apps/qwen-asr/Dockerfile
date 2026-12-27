# Self-contained ASR runtime image (Cohere Transcribe 2 via transcribe.cpp) for Intel Arc Vulkan in k3s.
#
# Build & import into k3s on `pc`:
#   docker build -t localhost/qwen-asr:v2 apps/qwen-asr
#   docker save localhost/qwen-asr:v2 | sudo k3s ctr images import -

FROM ubuntu:26.04 AS builder

ARG TRANSCRIBE_REPO=https://github.com/handy-computer/transcribe.cpp.git
ARG TRANSCRIBE_REV=fcdf11ce393741db1bf7a84c9d3b6d74c6684866
ARG BUILD_JOBS=4

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    ca-certificates \
    cmake \
    git \
    glslc \
    libvulkan-dev \
    ninja-build \
    spirv-headers \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
RUN git clone "${TRANSCRIBE_REPO}" transcribe.cpp \
    && cd transcribe.cpp \
    && git checkout "${TRANSCRIBE_REV}" \
    && git submodule update --init --recursive

RUN cmake -S /src/transcribe.cpp -B /build -G Ninja \
    -DCMAKE_BUILD_TYPE=Release \
    -DTRANSCRIBE_VULKAN=ON \
    -DTRANSCRIBE_BUILD_SHARED=ON \
    -DTRANSCRIBE_BUILD_TESTS=OFF \
    -DTRANSCRIBE_USE_SYSTEM_BLAS=OFF \
    -DTRANSCRIBE_BUILD_EXAMPLES=OFF \
    && cmake --build /build --target transcribe -j "${BUILD_JOBS}" \
    && mkdir -p /dist/lib \
    && find /build -maxdepth 4 \( -name '*.so' -o -name '*.so.*' \) -exec cp -P {} /dist/lib/ \;

FROM ubuntu:26.04

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    ffmpeg \
    libvulkan1 \
    mesa-vulkan-drivers \
    python3 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY --from=builder /dist/lib/ /app/lib/
COPY --from=builder /src/transcribe.cpp/bindings/python/src/ /app/python/
COPY src/qwen_backend.py /app/qwen_backend.py
COPY src/gateway.py /app/gateway.py

ENV PYTHONPATH=/app/python \
    TRANSCRIBE_LIBRARY=/app/lib/libtranscribe.so \
    LD_LIBRARY_PATH=/app/lib \
    PYTHONUNBUFFERED=1
