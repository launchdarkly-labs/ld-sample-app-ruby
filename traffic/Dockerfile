# Runs the traffic generator in a container, next to the store.
#
#   docker build -t togglewear-traffic traffic
#   docker run --rm -e LD_SDK_KEY=<your SDK key> togglewear-traffic

FROM python:3.15-slim

# A container can start before LaunchDarkly is ready for it, so keep trying
# to connect for three minutes.
ENV TRAFFIC_START_WAIT=180 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /traffic

COPY requirements.txt .
RUN pip install --requirement requirements.txt

COPY generate.py .

RUN useradd --system --no-create-home traffic
USER traffic

CMD ["python", "generate.py"]
