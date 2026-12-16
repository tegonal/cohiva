# Build stage
FROM python:3.13-bookworm AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Install build dependencies
RUN apt-get update && \
    apt-get install -y --no-install-recommends build-essential libmariadb-dev libfreetype-dev libjpeg-dev libheif-dev libffi-dev
# Install uv
RUN pip install uv

# Install dependencies
WORKDIR /cohiva
COPY . .
# Disable development dependencies
ENV UV_NO_DEV=1
# Sync directly into the system python environment
ENV UV_PROJECT_ENVIRONMENT=/usr/local
RUN uv sync --locked

# Remove unnecessary stuff from /usr/local/
RUN find /usr/local/lib -type d -name '__pycache__' -exec rm -rf {} + && \
    find /usr/local/lib -type f -name '*.dist-info' -exec rm -rf {} +

# Remove unnecessary stuff from /cohiva
RUN rm -rf .venv* demo-data *.log && \
    find . -type d -name '__pycache__' -exec rm -rf {} +

#################
# Runtime stage #
#################
FROM python:3.13-slim-bookworm AS cohiva-platform-os

# Set environment variables to ensure LibreOffice runs in headless mode
ENV DEBIAN_FRONTEND=noninteractive
ENV LIBREOFFICE_HEADLESS=1

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Install runtime dependencies
RUN apt-get update && \
    apt-get install -y --no-install-recommends libreoffice-writer-nogui mariadb-client locales media-types fonts-lato fonts-liberation rsync && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/* && \
    rm -f /usr/bin/mariadb* /usr/bin/resolve_stack_dump /usr/bin/perror /usr/bin/my_print_defaults && \
    sed -i '/^#.*de_CH.UTF-8/s/^# *//' /etc/locale.gen && locale-gen de_CH.UTF-8 && update-locale LANG=de_CH.UTF-8

# Set locale to de_CH.UTF-8
ENV LANG=de_CH.UTF-8 \
    LC_ALL=de_CH.UTF-8

FROM cohiva-platform-os AS cohiva-platform-django

COPY --from=builder /usr/local /usr/local
COPY --from=builder /cohiva /cohiva

WORKDIR /cohiva

# optional gunicorn tuning vars
ENV GUNICORN_WORKERS=2
ENV GUNICORN_BIND=0.0.0.0:8000
ENV GUNICORN_LOG_LEVEL=info
#ENV GUNICORN_TIMEOUT=120
#ENV DJANGO_DEBUG=1
EXPOSE 8000

# Set git tag and commit as labels and environment variables
ARG GIT_TAG=""
ARG GIT_COMMIT=""
LABEL org.opencontainers.image.version=${GIT_TAG}
LABEL org.opencontainers.image.revision=${GIT_COMMIT}
ENV COHIVA_GIT_TAG=${GIT_TAG}
ENV COHIVA_GIT_COMMIT=${GIT_COMMIT}

FROM cohiva-platform-django AS cohiva-platform-app

# Create directory for static files
RUN mkdir -p /tmp/static
RUN mkdir -p /instance_files/override_files

# Create directories for instance-specific files and logs
RUN mkdir -p /var/www/cohiva/django-test/log
RUN mkdir -p /var/www/cohiva/django-production/log

# Set environment variable for instance path to match docker-compose
ENV COHIVA_INSTANCE_PATH=/instance_files/override_files

# Create entrypoint script for initialization
COPY docker-entrypoint.sh /usr/local/bin/
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
#ENV GUNICORN_CMD_ARGS="--workers ${GUNICORN_WORKERS} --bind ${GUNICORN_BIND} --timeout ${GUNICORN_TIMEOUT}"
ENV GUNICORN_CMD_ARGS="--workers ${GUNICORN_WORKERS} --bind ${GUNICORN_BIND} --log-level ${GUNICORN_LOG_LEVEL}}"
CMD ["gunicorn", "cohiva.wsgi:application"]
