# Seedsmith service. Pattern copied from RealmWeaver-MADWE's Dockerfile.
#   docker build -t seedsmith .
#   docker run -p 8000:8000 -e ACCESS_TOKEN seedsmith
#   docker build --target wasm-files -o build/map .   (only the map files, for scripts/compare_map.py)

# Map: cubiomes (MIT) and map/wasm.c built to WebAssembly. Only the output and cubiomes' licence
# reach the service image; the 3.3 GB Emscripten image and the cubiomes source stay in this stage.
FROM emscripten/emsdk:7.0.5@sha256:b65cf3fb6a6737d45401458342164e1e5a1f20b5917bc4dc6c445bae6a0f10c1 AS wasm
ARG CUBIOMES_COMMIT=e61f90580cbdd883214a8054670dacae655e59c0
RUN git clone -q https://github.com/Cubitect/cubiomes.git /cubiomes \
    && git -C /cubiomes checkout -q "$CUBIOMES_COMMIT"
COPY map/wasm.c /map/wasm.c
WORKDIR /cubiomes
RUN mkdir /out \
    && emcc -O2 -I. /map/wasm.c biomenoise.c biomes.c finders.c generator.c layers.c noise.c quadbase.c util.c -lm \
       -sMODULARIZE=1 -sEXPORT_NAME=Cubiomes -sALLOW_MEMORY_GROWTH=1 -sENVIRONMENT=web,node \
       -sEXPORTED_FUNCTIONS=_map_set_seed,_map_starts,_map_biome_grid,_map_biome_at,_map_viable,_map_village_plains_biome,_map_biome_name,_map_biome_color,_malloc,_free \
       -sEXPORTED_RUNTIME_METHODS=UTF8ToString,HEAP32 \
       -o /out/cubiomes.js \
    && cp LICENSE /out/cubiomes-LICENSE.txt

FROM scratch AS wasm-files
COPY --from=wasm /out/ /

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src \
    PORT=8000

RUN useradd --create-home app
WORKDIR /app

COPY requirements-service.txt .
RUN pip install -r requirements-service.txt

COPY src/ src/
COPY --from=wasm /out/ src/seedsmith/static/map/

USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT', '8000'), timeout=3)"
# One worker: the rate limit and daily budget are counted per process
CMD ["sh", "-c", "exec uvicorn seedsmith.service:app --host 0.0.0.0 --port ${PORT} --workers 1"]
