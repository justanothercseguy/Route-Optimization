# API + C++ solver in one container (used for Render / any Docker host).
# Stage 1: build the solver.
FROM debian:bookworm-slim AS build
RUN apt-get update && apt-get install -y --no-install-recommends g++ cmake make && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY solver/ solver/
RUN cmake -S solver -B solver/build -DCMAKE_BUILD_TYPE=Release -DVRP_BUILD_TESTS=OFF \
 && cmake --build solver/build -j2

# Stage 2: slim Python runtime.
FROM python:3.12-slim
WORKDIR /app
COPY api/requirements.txt api/requirements.txt
RUN pip install --no-cache-dir -r api/requirements.txt
COPY api/ api/
COPY bench/__init__.py bench/vrp_io.py bench/evaluate_amazon.py bench/fetch_amazon_demo.py bench/
COPY bench/parsers/ bench/parsers/
COPY results/ results/
COPY roads/__init__.py roads/areas.py roads/streetmap.py roads/road_matrix.py roads/conditions.py roads/traffic.py roads/traffic_profile.py roads/
# Street maps are downloaded when a city is first used. Maps copied into deploy/areas are used
# right away (see docs/DEPLOY.md).
COPY deploy/ deploy/
COPY --from=build /src/solver/build/vrp_solver /app/bin/vrp_solver
ENV VRP_SOLVER=/app/bin/vrp_solver PYTHONUNBUFFERED=1 \
    AREAS_DIR=/app/deploy/areas AMAZON_DIR=/app/deploy/amazon
EXPOSE 8000
CMD ["sh", "-c", "uvicorn api.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
