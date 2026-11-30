FROM maven:3.9-eclipse-temurin-21 AS analyzer
WORKDIR /src
COPY --from=spoon pom.xml .
COPY --from=spoon src ./src
RUN mvn -B -q package

FROM python:3.11-slim-trixie

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# 系统依赖：git（克隆仓库）、gcc（编译 tree-sitter / bcrypt 等 C 扩展）
RUN apt-get update && apt-get install -y --no-install-recommends \
        git \
        openjdk-21-jre-headless \
        build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
COPY --from=analyzer /src/target/spoon-analyzer.jar /spoon-analyzer/spoon-analyzer.jar

# Exercise both the bundled runtime and analyzer before publishing the image.
RUN mkdir /tmp/spoon-check \
    && echo 'class Sample { void entry() { helper(); } void helper() {} }' > /tmp/spoon-check/Sample.java \
    && java -jar /spoon-analyzer/spoon-analyzer.jar --source /tmp/spoon-check > /tmp/spoon-check/result.json \
    && python -c "import json; assert any('helper' in str(edge) for edge in json.load(open('/tmp/spoon-check/result.json'))['call_edges'])" \
    && rm -r /tmp/spoon-check

EXPOSE 8000

# 开发模式：挂载源码 + --reload
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]
