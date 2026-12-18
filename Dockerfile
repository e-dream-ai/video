FROM nvidia/cuda:12.8.0-cudnn-devel-ubuntu22.04 AS ffmpeg-builder

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        build-essential \
        pkg-config \
        yasm \
        nasm \
        git \
        wget \
        libx264-dev \
        libx265-dev \
        libnuma-dev \
        libvpx-dev \
        libfdk-aac-dev \
        libmp3lame-dev \
        libopus-dev \
        libfreetype6-dev \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

RUN git clone --depth 1 --branch sdk/13.0 https://git.videolan.org/git/ffmpeg/nv-codec-headers.git /tmp/nv-codec-headers && \
    cd /tmp/nv-codec-headers && \
    make install

RUN git clone --depth 1 --branch n8.1 https://github.com/FFmpeg/FFmpeg.git /tmp/ffmpeg && \
    cd /tmp/ffmpeg && \
    ./configure \
        --prefix=/usr/local \
        --enable-gpl \
        --enable-nonfree \
        --enable-cuda-nvcc \
        --enable-cuvid \
        --enable-nvenc \
        --enable-nvdec \
        --enable-libx264 \
        --enable-libx265 \
        --enable-libvpx \
        --enable-libfdk-aac \
        --enable-libmp3lame \
        --enable-libopus \
        --enable-libfreetype \
        --extra-cflags="-I/usr/local/cuda/include" \
        --extra-ldflags="-L/usr/local/cuda/lib64" \
        --nvccflags="-gencode arch=compute_75,code=sm_75 -O2" \
    && make -j$(nproc) \
    && make install

ARG NVCODEC_CONTAINER_FIX_COMMIT=e70e1af6c3987938d59c43673b2ccce506192614

RUN git init -q /tmp/nvcodec-container-fix && \
    cd /tmp/nvcodec-container-fix && \
    git fetch -q --depth 1 https://github.com/Lixsp11/nvcodec-container-fix.git "${NVCODEC_CONTAINER_FIX_COMMIT}" && \
    git checkout -q FETCH_HEAD && \
    make test && \
    make libnvcodec_container_fix.so

FROM nvidia/cuda:12.8.0-cudnn-runtime-ubuntu22.04

COPY --from=ffmpeg-builder /usr/local/bin/ffmpeg /usr/local/bin/ffmpeg
COPY --from=ffmpeg-builder /usr/local/bin/ffprobe /usr/local/bin/ffprobe
COPY --from=ffmpeg-builder /usr/local/lib/*.so* /usr/local/lib/

WORKDIR /app

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        python3 \
        python3-pip \
        git \
        libx264-163 \
        libx265-199 \
        libvpx7 \
        libfdk-aac2 \
        libmp3lame0 \
        libopus0 \
        libfreetype6 \
        libnuma1 \
    && apt-get clean && rm -rf /var/lib/apt/lists/* \
    && ldconfig

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY handler.py /app/handler.py
COPY clients/ /app/clients/
COPY utils/ /app/utils/
COPY constants/ /app/constants/

COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

COPY --from=ffmpeg-builder /tmp/nvcodec-container-fix/libnvcodec_container_fix.so /usr/local/lib/libnvcodec_container_fix.so
ENV LD_PRELOAD=/usr/local/lib/libnvcodec_container_fix.so

RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --create-home --shell /usr/sbin/nologin app \
    && mkdir -p /app/assets \
    && chown app:app /app/assets

USER 10001:10001

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["python3", "-u", "/app/handler.py"]
