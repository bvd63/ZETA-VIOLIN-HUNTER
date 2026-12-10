FROM mcr.microsoft.com/playwright/python:v1.47.0-noble

WORKDIR /app
ENV ZETA_VISUAL_MODEL=/opt/zeta/dinov2.onnx OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Fetch the versioned public model at build time. Startup and inference work offline.
RUN mkdir -p /opt/zeta && python -c "from urllib.request import urlretrieve; urlretrieve('https://huggingface.co/Xenova/dinov2-small/resolve/c2bb04a51fab207c420665f1946016107bffc701/onnx/model_quantized.onnx','/opt/zeta/dinov2.onnx')" && echo '3afdc8bc63b50558d6e5770f5b799bb82455c2311183a2de43803f343a29d917  /opt/zeta/dinov2.onnx' | sha256sum -c -

COPY . .

CMD ["python", "main.py"]
