FROM eclipse-temurin:21-jdk-noble AS builder
WORKDIR /workspace

COPY gradlew settings.gradle build.gradle ./
COPY gradle ./gradle
RUN sed -i 's/\r$//' ./gradlew && chmod +x ./gradlew && ./gradlew --no-daemon dependencies

COPY src ./src
RUN ./gradlew --no-daemon bootJar \
    && mkdir -p /workspace/out \
    && found="" \
    && for f in build/libs/*.jar; do \
         case "$f" in *-plain.jar) continue ;; esac; \
         if [ -n "$found" ]; then echo "Expected a single bootJar artifact" >&2; exit 1; fi; \
         found="$f"; \
       done \
    && [ -n "$found" ] \
    && cp "$found" /workspace/out/app.jar

FROM eclipse-temurin:21-jre-noble AS runtime
WORKDIR /app

RUN groupadd --system app && useradd --system --gid app app
COPY --from=builder --chown=app:app /workspace/out/app.jar /app/app.jar
USER app

EXPOSE 8080
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
